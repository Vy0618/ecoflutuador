"""Seleção geométrica de um alvo; o prazo do comando pertence ao coordenador."""
from dataclasses import dataclass
import time
import math
from .detection.types import Detection


@dataclass(frozen=True)
class Decision:
    command: str = 's'
    target: Detection | None = None
    arrived: bool = False
    association: str = 'sem candidato compatível'


class Navigation:
    def __init__(self, config, *, clock=time.monotonic):
        self.bottom = config['display']['bottom_zone_ratio']
        settings = config['navigation']
        self.max_distance = settings['target_max_distance_px']
        self.distance_growth = settings['target_distance_growth_px_s']
        self.distance_cap = settings['target_distance_cap_px']
        self.max_size_ratio = settings['target_max_size_ratio']
        self.approach_size_ratio = settings['target_approach_size_ratio']
        self.approach_growth_s = settings['target_approach_growth_ms'] / 1000
        self.ambiguity_margin = settings['target_ambiguity_margin']
        self.clock = clock
        self.reacquire_s = settings['target_reacquire_ms'] / 1000
        self.last_associated_at = None
        self.last_capture_at = None
        self.margin = settings['horizontal_hysteresis_ratio']
        self.smoothing_s = settings['horizontal_smoothing_ms'] / 1000
        self.max_lag_ratio = settings['horizontal_max_lag_ratio']
        self.steering_x_ratio = None
        self.allowed = set(config[config['detector']]['detection_types'])
        self.target = None
        self.arrived = False
        self.direction = 's'

    def expire(self):
        """Libera o alvo pelo relógio, mesmo sem novas inferências."""
        if (self.last_associated_at is not None
                and self.clock() >= self.last_associated_at + self.reacquire_s):
            self.target = None
            self.last_associated_at = None
            self.last_capture_at = None
            # Chegada encerra a aproximação até uma nova janela da ESP32.
            self.direction = 's'
            self.steering_x_ratio = None
            return True
        return False

    def _associate(self, candidates, captured_at, height):
        # O intervalo é entre capturas, não entre conclusões da inferência.
        elapsed = max(0, captured_at - self.last_capture_at)
        radius = min(self.distance_cap, self.max_distance + self.distance_growth * elapsed)
        old = self.target.bbox
        old_w, old_h = old[2] - old[0], old[3] - old[1]
        x, y = self.target.centroid
        ranked = []
        for candidate in candidates:
            if candidate.class_name != self.target.class_name:
                continue
            box = candidate.bbox
            w, h = box[2] - box[0], box[3] - box[1]
            distance = math.hypot(candidate.centroid[0] - x, candidate.centroid[1] - y)
            size_ratio = max(w / old_w, old_w / w, h / old_h, old_h / h)
            if distance > radius:
                continue
            intersection = max(0, min(old[2], box[2]) - max(old[0], box[0])) * max(
                0, min(old[3], box[3]) - max(old[1], box[1]))
            iou = intersection / (old_w * old_h + w * h - intersection)
            size_limit = self.max_size_ratio
            cx, cy = candidate.centroid
            # Exceção restrita à aproximação final: alvo conhecido perto da
            # linha, descendo, alinhado e com sobreposição. Não basta estar abaixo.
            if (height * max(0, self.bottom - .15) <= y < height * self.bottom
                    and cy >= height * self.bottom and cy > y
                    and abs(cx - x) <= old_w / 2 and iou >= .10):
                size_limit += (self.approach_size_ratio - self.max_size_ratio) * min(
                    1, elapsed / self.approach_growth_s)
            if size_ratio > size_limit + 1e-9:
                continue
            # Menor custo é melhor. Sobreposição ajuda, mas não é obrigatória.
            cost = (.60 * distance / radius
                    + .25 * math.log(size_ratio) / math.log(size_limit)
                    + .15 * (1 - iou))
            ranked.append((cost, candidate))
        ranked.sort(key=lambda item: item[0])
        if not ranked:
            return None, 'sem candidato compatível'
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] <= self.ambiguity_margin:
            return None, 'ambígua'
        return ranked[0][1], 'associado'

    def _steering_position(self, x, width, captured_at):
        """Suaviza somente a direção; associação e chegada usam a caixa real."""
        measured = x / width
        if self.steering_x_ratio is None or self.smoothing_s == 0:
            filtered = measured
        else:
            elapsed = max(0, captured_at - self.last_capture_at)
            alpha = -math.expm1(-elapsed / self.smoothing_s)
            filtered = self.steering_x_ratio + alpha * (measured - self.steering_x_ratio)
            # Limita o desvio em relação à medição atual, inclusive em saltos.
            filtered = min(measured + self.max_lag_ratio,
                           max(measured - self.max_lag_ratio, filtered))
        self.steering_x_ratio = filtered
        return filtered * width

    def update(self, detections, width, height, *, observed_at=None, captured_at=None):
        self.expire()
        if self.arrived:
            return Decision('s', arrived=True, association='chegada mantida')
        observed_at = self.clock() if observed_at is None else observed_at
        captured_at = observed_at if captured_at is None else captured_at
        if self.clock() >= observed_at + self.reacquire_s:
            return Decision()
        candidates = [d for d in detections if d.class_name in self.allowed
                      and all(math.isfinite(v) for v in d.bbox)
                      and d.bbox[2] > d.bbox[0] and d.bbox[3] > d.bbox[1]]
        if self.target is None:
            selected = max(candidates, key=lambda d: (d.bbox[2] - d.bbox[0]) *
                           (d.bbox[3] - d.bbox[1]), default=None)
            association = 'novo alvo' if selected is not None else 'sem candidato compatível'
        else:
            if captured_at < self.last_capture_at:
                return Decision(association='captura fora de ordem')
            selected, association = self._associate(candidates, captured_at, height)
        if selected is None:
            return Decision(association=association)
        self.target = selected
        self.last_associated_at = observed_at
        x, y = selected.centroid
        steering_x = self._steering_position(x, width, captured_at)
        self.last_capture_at = captured_at
        self.arrived = self.arrived or y >= height * self.bottom
        if self.arrived:
            self.direction = 's'
            return Decision('s', selected, True, association)
        left, right, margin = width / 3, width * 2 / 3, width * self.margin
        # Histerese apenas nas bordas das regiões; evita alternância por poucos pixels.
        if self.direction == 'd':
            left += margin
        elif self.direction == 'a':
            right -= margin
        elif self.direction == 'w':
            left -= margin
            right += margin
        # Alvo à esquerda: motor direito (d). À direita: motor esquerdo (a).
        self.direction = 'd' if steering_x < left else 'a' if steering_x > right else 'w'
        return Decision(self.direction, selected, association=association)

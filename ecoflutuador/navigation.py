"""Seleção geométrica de um alvo; o prazo do comando pertence ao coordenador."""
from dataclasses import dataclass
from .detection.types import Detection


@dataclass(frozen=True)
class Decision:
    command: str = 's'
    target: Detection | None = None
    arrived: bool = False


class Navigation:
    def __init__(self, config):
        self.bottom = config['display']['bottom_zone_ratio']
        settings = config['navigation']
        self.max_distance = settings['target_max_distance_px']
        self.missing_limit = settings['target_missing_frames']
        self.margin = settings['horizontal_hysteresis_ratio']
        self.allowed = set(config[config['detector']]['detection_types'])
        self.target = None
        self.missing = 0
        self.arrived = False
        self.direction = 's'

    def update(self, detections, width, height):
        candidates = [d for d in detections if d.class_name in self.allowed]
        if self.target is None:
            selected = max(candidates, key=lambda d: (d.bbox[2] - d.bbox[0]) *
                           (d.bbox[3] - d.bbox[1]), default=None)
        else:
            x, y = self.target.centroid
            matches = [d for d in candidates if d.class_name == self.target.class_name
                       and (d.centroid[0] - x)**2 + (d.centroid[1] - y)**2 <= self.max_distance**2]
            selected = min(matches, key=lambda d: (d.centroid[0] - x)**2 +
                           (d.centroid[1] - y)**2, default=None)
        if selected is None:
            self.missing += 1
            if self.missing >= self.missing_limit:
                self.target = None
                self.arrived = False
                self.direction = 's'
            return Decision()
        self.target, self.missing = selected, 0
        x, y = selected.centroid
        self.arrived = self.arrived or y >= height * self.bottom
        if self.arrived:
            self.direction = 's'
            return Decision('s', selected, True)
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
        self.direction = 'd' if x < left else 'a' if x > right else 'w'
        return Decision(self.direction, selected)

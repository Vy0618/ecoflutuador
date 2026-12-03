"""Coordenação de câmera, serial, inferência e navegação autônoma."""
from dataclasses import dataclass
from contextlib import ExitStack
import time

from .camera import Camera, Frame
from .serial_protocol import SerialProtocol
from .inference import Recognition
from .navigation import Navigation


@dataclass(frozen=True)
class Snapshot:
    state: str
    ready: bool
    activation_id: int
    preview: Frame | None
    recognition_frame: Frame | None


class Coordinator:
    def __init__(self, config, link, camera, *, clock=time.monotonic, diagnostic=None):
        self.config, self.link, self.camera = config, link, camera
        self.clock = clock
        self.diagnostic = diagnostic
        self._window = None
        self._valid_after = clock()
        self._last_frame = None
        self._next_send = 0.0
        self.navigation = Navigation(config, clock=clock)
        self._command = 's'
        self._valid_until = 0.0
        self._last_result = -1
        self._sent_command = 's'

    def _trace(self, message):
        if self.diagnostic is not None:
            self.diagnostic(f"[controle {self.clock():.3f}] {message}")

    @property
    def command(self):
        return self._command if (not self.navigation.arrived and self.link.gate.movement_allowed
                                 and self.clock() < self._valid_until) else 's'

    def accept(self, result):
        """Somente resultados novos, da janela atual, renovam o movimento."""
        if (result is None or not self.link.gate.recognition_enabled
                or result.activation_id != self.link.gate.activation_id
                or result.frame.captured_at < self._valid_after
                or result.frame.sequence <= self._last_result):
            return False
        self._last_result = result.frame.sequence
        # Resultado recém-concluído pode ter vindo de uma imagem já obsoleta.
        max_age = self.config['navigation']['max_result_age_ms'] / 1000
        if not result.frame.captured_at <= result.completed_at <= self.clock():
            self._trace(f"frame={result.frame.sequence} rejeitado: tempos inválidos")
            return False
        if self.clock() - result.frame.captured_at >= max_age:
            self._trace(f"frame={result.frame.sequence} rejeitado: imagem antiga "
                        f"idade_ms={(self.clock() - result.frame.captured_at) * 1000:.0f}")
            return False
        deadline = result.completed_at + self.config['navigation']['target_hold_ms'] / 1000
        height, width = result.frame.image.shape[:2]
        was_arrived = self.navigation.arrived
        decision = self.navigation.update(result.detections, width, height,
                                          observed_at=result.completed_at,
                                          captured_at=result.frame.captured_at)
        if decision.arrived:
            self._command = 's'
            self._valid_until = 0.0
        elif decision.target is not None and deadline > self.clock():
            self._command = decision.command
            self._valid_until = deadline
        if decision.target is not None:
            self._trace(f"direcao x_medido={decision.target.centroid[0]:.1f} "
                        f"x_suavizado={self.navigation.steering_x_ratio * width:.1f} "
                        f"decisao={decision.command} comando={self.command} "
                        f"prazo_movimento={'vigente' if deadline > self.clock() else 'vencido'}")
        self._trace(f"frame={result.frame.sequence} "
                    f"inferencia_ms={(result.completed_at - result.frame.captured_at) * 1000:.0f} "
                    f"deteccoes={len(result.detections)} "
                    f"alvo={'associado' if decision.target is not None else 'ausente/sem associação'} "
                    f"associacao={decision.association} "
                    f"chegada={decision.arrived} comando={self.command} "
                    f"restante_ms={max(0, self._valid_until - self.clock()) * 1000:.0f}")
        # Resultado vazio não renova o prazo: conserva o comando só até vencer.
        return decision.arrived and not was_arrived

    def _sync_window(self):
        gate = self.link.gate
        window = (gate.recognition_enabled, gate.activation_id)
        if window != self._window:
            self._window = window
            self._valid_after = self.clock()
            self._last_frame = None
            self._next_send = 0.0
            self.navigation = Navigation(self.config, clock=self.clock)
            self._command = self._sent_command = 's'
            self._valid_until = 0.0
            self._last_result = -1

    def send_pending(self):
        """Revalida a janela e envia a decisão mais recente, após a inferência."""
        self.link.poll()
        self._sync_window()
        if self.navigation.expire():
            self._trace("alvo liberado: prazo de recuperação encerrado")
        command = self.command
        if self.link.ready and (command != self._sent_command or self.clock() >= self._next_send):
            if command != self._sent_command:
                self._trace(f"comando={command} anterior={self._sent_command} "
                            f"restante_ms={max(0, self._valid_until - self.clock()) * 1000:.0f}")
            self.link.send(command, activation_id=self.link.gate.activation_id,
                           valid_until=self._valid_until)
            self._sent_command = command
            if command != 's' and self.clock() >= self._valid_until:
                self.link.send('s')
                self._sent_command = 's'
            self._next_send = self.clock() + self.config["runtime"]["command_interval_s"]
        # send() também lê a UART; sincroniza antes de aceitar qualquer frame.
        self._sync_window()

    def step(self, *, send_commands=True):
        self.link.poll()
        self._sync_window()
        if send_commands:
            self.send_pending()
        gate = self.link.gate
        preview = self.camera.latest()
        frame = None
        if (gate.recognition_enabled and preview is not None
                and preview.captured_at >= self._valid_after
                and preview.sequence != self._last_frame):
            frame = preview
            self._last_frame = preview.sequence
        return Snapshot(gate.state.value, self.link.ready, gate.activation_id, preview, frame)


def run(config, *, duration=None, link_factory=SerialProtocol, camera_factory=Camera,
        clock=time.monotonic, sleep=time.sleep, report=print, diagnostics=False):
    cv2 = None
    if config["display"]["enabled"]:
        import cv2
    started = clock()
    previous = None
    window_shown = False
    next_display = 0.0
    # Fecha a UART (e solicita parada) antes de aguardar a câmera encerrar.
    with ExitStack() as cleanup:
        if cv2 is not None:
            cleanup.callback(cv2.destroyAllWindows)
        recognition = Recognition(config)
        cleanup.callback(recognition.close)
        camera = camera_factory(config["camera"])
        cleanup.callback(camera.close)
        recognition_only = config["serial"]["output"] == "none"
        coordinator = None
        if not recognition_only:
            link = link_factory(config["serial"]["port"], output=config["serial"]["output"])
            cleanup.callback(link.close)
            coordinator = Coordinator(config, link, camera, clock=clock,
                                      diagnostic=report if diagnostics else None)
            if diagnostics:
                report(f"Idade máxima da imagem: {config['navigation']['max_result_age_ms']} ms | "
                       f"Recuperação do alvo: {config['navigation']['target_reacquire_ms']} ms | "
                       f"Retenção: {config['navigation']['target_hold_ms']} ms | "
                       f"reenvio: {config['runtime']['command_interval_s'] * 1000:g} ms")
        while duration is None or clock() - started < duration:
            if recognition_only:
                preview = camera.latest()
                snapshot = Snapshot("reconhecimento_ativo", True, 1, preview, preview)
            else:
                snapshot = coordinator.step(send_commands=False)
            result = recognition.step(snapshot)
            if coordinator is not None and coordinator.accept(result):
                report("Objetivo detectado: centro da caixa alcançou a linha inferior; parada solicitada.")
            if coordinator is not None:
                coordinator.send_pending()
            status = (snapshot.ready, snapshot.state, snapshot.activation_id)
            if status != previous:
                report(f"{'Pronto' if snapshot.ready else 'Configurando ESP32'} | "
                       f"{snapshot.state} | janela {snapshot.activation_id}")
                previous = status
            if cv2 is not None and clock() >= next_display:
                next_display = clock() + .1
                if window_shown and cv2.getWindowProperty("EcoFlutuador", cv2.WND_PROP_VISIBLE) < 1:
                    break
                if snapshot.preview is not None:
                    # Desenha caixas sobre o próprio frame analisado, não sobre
                    # outra imagem da câmera. Não mostra resultados antigos.
                    visible = result if result is not None and clock() - result.completed_at < .5 else None
                    image = (visible.frame.image if visible else snapshot.preview.image).copy()
                    if visible:
                        for detection in visible.detections:
                            x1, y1, x2, y2 = detection.bbox
                            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 0), 2)
                            cv2.putText(image, f"{detection.class_name} {detection.confidence:.2f}",
                                        (x1, max(15, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX,
                                        .5, (0, 255, 0), 1)
                    cv2.putText(image, snapshot.state, (10, 25), cv2.FONT_HERSHEY_SIMPLEX,
                                .6, (0, 255, 255), 1)
                    height, width = image.shape[:2]
                    bottom = int(height * config['display']['bottom_zone_ratio'])
                    for x in (width // 3, width * 2 // 3):
                        cv2.line(image, (x, 0), (x, bottom), (255, 180, 0), 1)
                    cv2.line(image, (0, bottom), (width - 1, bottom), (0, 0, 255), 2)
                    label = (f"{config['detector']} | sem saídas" if recognition_only else
                             f"{config['detector']} | comando: {coordinator.command}")
                    cv2.putText(image, label, (10, 50),
                                cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 255, 255), 1)
                    if coordinator is not None and coordinator.navigation.arrived:
                        cv2.putText(image, "OBJETIVO DETECTADO", (10, 75), cv2.FONT_HERSHEY_SIMPLEX,
                                    .6, (0, 255, 0), 2)
                    cv2.imshow("EcoFlutuador", image)
                    window_shown = True
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
            sleep(config["runtime"]["control_interval_s"])

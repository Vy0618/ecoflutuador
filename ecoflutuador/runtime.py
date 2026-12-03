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
    def __init__(self, config, link, camera, *, clock=time.monotonic):
        self.config, self.link, self.camera = config, link, camera
        self.clock = clock
        self._window = None
        self._valid_after = clock()
        self._last_frame = None
        self._next_send = 0.0
        self.navigation = Navigation(config)
        self._command = 's'
        self._valid_until = 0.0
        self._last_result = -1
        self._sent_command = 's'

    @property
    def command(self):
        return self._command if self.link.gate.movement_allowed and self.clock() < self._valid_until else 's'

    def accept(self, result):
        """Somente resultados novos, da janela atual, renovam o movimento."""
        if (result is None or not self.link.gate.recognition_enabled
                or result.activation_id != self.link.gate.activation_id
                or result.frame.captured_at < self._valid_after
                or result.frame.sequence <= self._last_result):
            return False
        self._last_result = result.frame.sequence
        # Resultado recém-concluído pode ter vindo de uma imagem já obsoleta.
        hold = self.config['navigation']['target_hold_ms'] / 1000
        if not result.frame.captured_at <= result.completed_at <= self.clock():
            return False
        if self.clock() - result.frame.captured_at >= hold:
            return False
        deadline = result.completed_at + self.config['navigation']['target_hold_ms'] / 1000
        if result.completed_at > self.clock() or deadline <= self.clock():
            return False
        height, width = result.frame.image.shape[:2]
        was_arrived = self.navigation.arrived
        decision = self.navigation.update(result.detections, width, height)
        if decision.target is not None:
            self._command = decision.command
            self._valid_until = deadline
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
            self.navigation = Navigation(self.config)
            self._command = self._sent_command = 's'
            self._valid_until = 0.0
            self._last_result = -1

    def step(self):
        self.link.poll()
        self._sync_window()
        command = self.command
        if self.link.ready and (command != self._sent_command or self.clock() >= self._next_send):
            self.link.send(command, activation_id=self.link.gate.activation_id,
                           valid_until=self._valid_until)
            self._sent_command = command
            if command != 's' and self.clock() >= self._valid_until:
                self.link.send('s')
                self._sent_command = 's'
            self._next_send = self.clock() + self.config["runtime"]["command_interval_s"]
        # send() também lê a UART; sincroniza antes de aceitar qualquer frame.
        self._sync_window()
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
        clock=time.monotonic, sleep=time.sleep, report=print):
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
            coordinator = Coordinator(config, link, camera, clock=clock)
        while duration is None or clock() - started < duration:
            if recognition_only:
                preview = camera.latest()
                snapshot = Snapshot("reconhecimento_ativo", True, 1, preview, preview)
            else:
                snapshot = coordinator.step()
            result = recognition.step(snapshot)
            if coordinator is not None and coordinator.accept(result):
                report("Objetivo detectado: centro da caixa alcançou a linha inferior; parada solicitada.")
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

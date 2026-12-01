"""Unico escritor da UART: ultima deteccao real e envio periodico."""
from threading import Event, Lock, Thread
from dataclasses import replace
import time

from .esp32_link import Esp32Link
from .navigation import Navigation, record_navigation


class AutonomousControl:
    SEND_INTERVAL_S = 0.1  # Menor que o watchdog de 3 s do firmware.

    def __init__(self, config, log, port=None, output="motors", ultrasonic=None,
                 link_factory=Esp32Link, clock=time.monotonic):
        self.config, self.log = config, log
        self.port, self.output, self.ultrasonic = port, output, ultrasonic
        self.link_factory, self.clock = link_factory, clock
        self.settings = config["runtime"]
        self.target_valid_s = config["navigation"]["target_hold_ms"] / 1000
        self.navigation_settings = {**config["navigation"],
            "bottom_zone_ratio": config["display"]["bottom_zone_ratio"],
            "allowed_classes": config[config["detector"]]["detection_types"]}
        self.navigation_settings.pop("target_hold_ms", None)
        self.navigation = Navigation(**self.navigation_settings)
        self.result = self.navigation.stop()
        self.lock = Lock()
        self.pending = None
        self.view = ("iniciando", self.result, [])
        self.recognition_epoch = 0
        self.recognition_enabled = not bool(port)
        self.stopped = Event()
        self.thread = None
        self.link = None
        self.state = None
        self.valid_after = self.clock()
        self.valid_until = 0.0
        self.last_capture = -1.0
        self.last_detection_at = None
        self.last_valid_command = "s"
        self.next_send = 0.0
        self.detections = []
        self.shutdown_error = None

    def start(self):
        self.thread = Thread(target=self._run, name="controle-uart", daemon=True)
        self.thread.start()

    def publish(self, result):
        with self.lock:
            self.pending = result

    def snapshot(self):
        with self.lock:
            return self.view

    def recognition_state(self):
        with self.lock:
            return self.recognition_enabled, self.recognition_epoch, self.valid_after

    def _state(self, state):
        if state != self.state:
            self.state = state
            self.log.record(evento="estado_controle", estado=state, comando=self.result.command)
        with self.lock:
            self.recognition_enabled = not self.port or bool(self.link and self.link.iniciar)
            self.view = (state, self.result, self.detections)

    def _reset(self, now):
        self.navigation = Navigation(**self.navigation_settings)
        self.result = self.navigation.stop()
        self.detections = []
        self.last_detection_at = None
        self.last_valid_command = "s"
        self.valid_until = 0.0
        self.next_send = 0.0
        with self.lock:
            self.valid_after = now
            self.recognition_epoch += 1
            self.recognition_enabled = not bool(self.port)
            self.pending = None

    def _serial_error(self, error):
        self.shutdown_error = f"{type(error).__name__}: {error}"
        self.log.record(evento="serial_falha", mensagem=self.shutdown_error)
        if self.link:
            try:
                self.link.close()
            except Exception as stop_error:
                self.log.record(evento="serial_parada_nao_confirmada", mensagem=str(stop_error))
            self.link = None
        self._reset(self.clock())
        self._state("erro_serial")
        self.stopped.set()

    def _expire_target(self):
        self.log.record(evento="perda_temporaria", comando="s")
        self.last_detection_at = None
        self.last_valid_command = "s"
        self.valid_until = 0.0
        self.next_send = 0.0
        self.result = self.navigation.stop()
        self.detections = []

    def tick(self):
        if self.port and self.link is None:
            self._state("conectando")
            self.link = self.link_factory(self.port, output=self.output,
                                          ultrasonic=self.ultrasonic, observer=self.log.record)
            self._reset(self.clock())
            self.log.record(evento="serial_conectada", porta=self.port, saida=self.output)
        if self.link:
            self.link.poll()
            if self.link.activation_changed:
                self._reset(self.clock())
                self.link.activation_changed = False
                self.link.send("s", force=True)
            if not self.link.iniciar:
                self._state("aguardando_sensor")
                return
        now = self.clock()
        with self.lock:
            packet, self.pending = self.pending, None
        if packet is not None:
            if (packet.captured_at < self.valid_after or packet.captured_at <= self.last_capture
                    or packet.completed_at > now):
                self.log.record(evento="deteccao_descartada", sequencia=packet.sequence,
                                motivo="imagem_repetida_ou_de_outra_janela")
            else:
                self.last_capture = packet.captured_at
                self.detections = packet.detections
                completed_before = self.navigation.approach_complete
                self.result = self.navigation.update(packet.detections, packet.width, packet.height)
                if self.result.approach_complete and not completed_before:
                    self.log.record(evento="objeto_detectado", comando="s",
                                    objeto=self.result.selected.class_name)
                if self.result.selected is None and now < self.valid_until:
                    self.result = replace(self.result, command=self.last_valid_command,
                                          region=self.navigation.horizontal_region,
                                          state="alvo_temporariamente_perdido")
                record_navigation(self.log, self.result, packet.detections,
                                  mode="serial" if self.port else "terminal")
                if self.result.selected is not None:
                    self.last_detection_at = packet.completed_at
                    self.valid_until = packet.completed_at + self.target_valid_s
                    if self.last_valid_command != self.result.command:
                        self.next_send = 0.0
                    self.last_valid_command = self.result.command
                    self.log.record(evento="alvo_valido", sequencia=packet.sequence,
                                    comando=self.last_valid_command, valido_ate=self.valid_until)
        now = self.clock()
        if self.last_detection_at is not None and now >= self.valid_until:
            self._expire_target()
        if self.link and now >= self.next_send:
            self.link.send(self.last_valid_command, force=True, valid_until=self.valid_until)
            self.next_send = now + self.SEND_INTERVAL_S
            if self.clock() >= self.valid_until:
                if self.last_detection_at is not None:
                    self._expire_target()
                    self.link.send("s", force=True)
        self._state("reconhecimento_ativo")

    def step(self):
        if self.stopped.is_set():
            return
        try:
            self.tick()
        except Exception as error:
            self._serial_error(error)

    def _run(self):
        try:
            while not self.stopped.is_set():
                self.step()
                self.stopped.wait(self.settings["control_interval_s"])
        finally:
            if self.link:
                try:
                    self.link.close()
                except Exception as error:
                    self.shutdown_error = self.shutdown_error or str(error)
                    self.log.record(evento="serial_parada_nao_confirmada", mensagem=str(error))
                self.link = None
            self.result = self.navigation.stop()
            self._state("erro_serial" if self.shutdown_error else "encerrado")

    def close(self):
        self.stopped.set()
        if self.thread:
            self.thread.join(timeout=2 * Esp32Link.READY_TIMEOUT + 5 * Esp32Link.ACK_TIMEOUT + 3)
            if self.thread.is_alive():
                raise RuntimeError("Controle serial nao encerrou dentro do prazo")
        if self.shutdown_error:
            raise RuntimeError(f"Falha na comunicacao serial: {self.shutdown_error}")

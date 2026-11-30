"""Unico proprietario da UART: navegacao, validade e recuperacao autonoma."""
from threading import Event, Lock, Thread
import time

from .esp32_link import Esp32Link
from .navigation import Navigation, record_navigation


class AutonomousControl:
    def __init__(self, config, log, port=None, output="motors", ultrasonic=None,
                 link_factory=Esp32Link, clock=time.monotonic):
        self.config, self.log = config, log
        self.port, self.output, self.ultrasonic = port, output, ultrasonic
        self.link_factory, self.clock = link_factory, clock
        self.settings = config["runtime"]
        self.navigation_settings = {**config["navigation"],
            "bottom_zone_ratio": config["display"]["bottom_zone_ratio"],
            "allowed_classes": config[config["detector"]]["detection_types"]}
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
        self.next_connect = 0.0
        self.retry_delay = self.settings["retry_initial_s"]
        self.connected_at = 0.0
        self.last_capture = -1.0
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
        self.valid_after = now
        self.valid_until = 0.0
        with self.lock:
            self.recognition_epoch += 1
            self.recognition_enabled = False if self.port else True
            self.pending = None

    def _disconnect(self, error):
        now = self.clock()
        self._reset(now)
        self.log.record(evento="serial_falha", mensagem=f"{type(error).__name__}: {error}",
                        nova_tentativa_s=self.retry_delay)
        if self.link:
            try:
                self.link.close()
            except Exception as stop_error:
                self.log.record(evento="serial_parada_nao_confirmada", mensagem=str(stop_error))
            self.link = None
        self.next_connect = self.clock() + self.retry_delay
        self.retry_delay = min(self.settings["retry_max_s"], self.retry_delay * 2)
        self._state("reconectando")

    def tick(self):
        now = self.clock()
        if self.port and self.link is None:
            if now < self.next_connect:
                self._state("reconectando")
                return
            self._state("conectando")
            self.link = self.link_factory(self.port, output=self.output,
                                          ultrasonic=self.ultrasonic, observer=self.log.record)
            self.connected_at = self.clock()
            self._reset(self.connected_at)
            self.log.record(evento="serial_conectada", porta=self.port, saida=self.output)
        if self.link:
            self.link.poll()
            if self.link.activation_changed:
                self._reset(self.clock())
                self.link.activation_changed = False
                self.link.send("s", force=True)
            if not self.link.iniciar:
                self.link.send("s")
                self._state("aguardando_sensor")
                return
            if self.clock() - self.connected_at >= self.settings["retry_max_s"]:
                self.retry_delay = self.settings["retry_initial_s"]
        now = self.clock()
        with self.lock:
            packet, self.pending = self.pending, None
        if packet is not None:
            age = now - packet.captured_at
            if (packet.captured_at < self.valid_after or packet.captured_at <= self.last_capture
                    or age < 0 or age >= self.settings["result_max_age_s"]):
                self.log.record(evento="deteccao_descartada", sequencia=packet.sequence,
                                idade_ms=age * 1000, inferencia_ms=packet.inference_ms, motivo="antiga_ou_anterior_a_reativacao")
            else:
                self.last_capture = packet.captured_at
                self.valid_until = packet.captured_at + self.settings["result_max_age_s"]
                self.detections = packet.detections
                self.result = self.navigation.update(packet.detections, packet.width, packet.height)
                # Perda de alvo nao renova indefinidamente a ultima decisao de movimento.
                if self.result.state == "alvo_temporariamente_perdido":
                    self.valid_until = min(self.valid_until,
                                           self.navigation.loss_started_at + self.navigation.target_hold_ms / 1000)
                record_navigation(self.log, self.result, packet.detections,
                                  mode="serial" if self.port else "terminal")
                self.log.record(evento="latencia_deteccao", sequencia=packet.sequence,
                                inferencia_ms=packet.inference_ms, idade_ms=age * 1000)
        now = self.clock()
        if now >= self.valid_until:
            self.result = self.navigation.stop()
            self.detections = []
            state = "aguardando_deteccao_recente"
        else:
            state = self.result.state
        if self.link:
            self.link.send(self.result.command, valid_until=self.valid_until)
            # O sensor pode ter mudado enquanto a confirmacao estava em transito.
            if self.link.activation_changed:
                self._reset(self.clock())
                self.link.activation_changed = False
                state = "aguardando_deteccao_recente" if self.link.iniciar else "aguardando_sensor"
            elif self.clock() >= self.valid_until and self.result.command != "s":
                self.result = self.navigation.stop()
                self.detections = []
                self.link.send("s", force=True)
                state = "aguardando_deteccao_recente"
        self._state(state)

    def step(self):
        """Um ciclo com recuperacao; tambem permite testes sem depender de threads."""
        try:
            self.tick()
        except Exception as error:
            self._disconnect(error)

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
                    self.shutdown_error = str(error)
                    self.log.record(evento="serial_parada_nao_confirmada", mensagem=str(error))
                self.link = None
            self.result = self.navigation.stop()
            self._state("encerrado")

    def close(self):
        self.stopped.set()
        if self.thread:
            # Handshake e ACK possuem limites; a porta e fechada pelo seu proprietario.
            self.thread.join(timeout=2 * Esp32Link.READY_TIMEOUT + 5 * Esp32Link.ACK_TIMEOUT + 3)
            if self.thread.is_alive():
                raise RuntimeError("Controle serial nao encerrou dentro do prazo")
        if self.shutdown_error:
            raise RuntimeError(f"Parada final nao confirmada: {self.shutdown_error}")

"""Envio serial de comandos de navegacao com confirmacao do ESP32."""
import time


class Esp32Link:
    BAUD = 115200
    READY_TIMEOUT = 8.0
    ACK_TIMEOUT = 1.0
    COMMAND_ACK_TIMEOUT = 0.1
    HEARTBEAT_INTERVAL = 1.0
    MAX_REPLY_BYTES = 128

    def __init__(self, port, output="oled", ultrasonic=None, observer=None):
        self.observer = observer
        if output not in ("oled", "motors"):
            raise ValueError("output deve ser oled ou motors")
        if ultrasonic is None:
            ultrasonic = output == "motors"
        if type(ultrasonic) is not bool:
            raise ValueError("ultrasonic deve ser booleano")
        self.output = output
        self.ultrasonic = ultrasonic
        try:
            import serial
        except ImportError as error:
            raise RuntimeError("Instale requirements.txt para usar a serial (pyserial)") from error
        self.connection = serial.Serial(port, self.BAUD, timeout=.1, write_timeout=.5)
        self.last_command = None
        self.last_sent_at = 0.0
        self.heartbeat_supported = False
        self.failed = False
        self.configured = False
        self.iniciar = False
        self.activation_changed = False
        self.reply_buffer = b""
        try:
            if self._write(b"?\n") != 2:
                raise OSError("Nao foi possivel consultar o ESP32")
            self._wait_for("CONFIG_REQUIRED", self.READY_TIMEOUT)
            self.send("s")
            configuration = f"{'OLED' if output == 'oled' else 'MOTORES'}:{int(ultrasonic)}"
            message = f"CONFIG:{configuration}\n".encode("ascii")
            if self._write(message) != len(message):
                raise OSError("Envio incompleto da configuracao ao ESP32")
            self._wait_for(f"CONFIG_OK:{configuration}", self.ACK_TIMEOUT)
            self._wait_for("READY", self.READY_TIMEOUT)
            self.send("s", force=True)
            self.activation_changed = False
            self.configured = True
        except BaseException:
            self._emergency_stop()
            self.connection.close()
            raise

    def _record(self, **fields):
        if self.observer:
            self.observer(**fields)

    def _write(self, message):
        count = self.connection.write(message)
        self._record(evento="serial_tx", mensagem=message.decode("ascii", errors="replace").strip(),
                     bytes_enviados=count)
        return count

    def _wait_for(self, expected, timeout):
        started = time.monotonic()
        deadline = started + timeout
        reads = 0
        while (time.monotonic() < deadline if expected is not None
               else self.connection.in_waiting and reads < 32):
            reads += 1
            self.reply_buffer += self.connection.readline(self.MAX_REPLY_BYTES - len(self.reply_buffer))
            if not self.reply_buffer.endswith(b"\n"):
                if len(self.reply_buffer) >= self.MAX_REPLY_BYTES:
                    raise RuntimeError("Resposta serial sem nova linha em 128 bytes")
                continue
            self._record(evento="serial_rx", mensagem=self.reply_buffer.decode("ascii", errors="replace").strip(),
                         bytes_hex=self.reply_buffer.hex())
            reply = self.reply_buffer.decode("ascii", errors="replace").strip()
            self.reply_buffer = b""
            if reply in ("INICIAR:0", "INICIAR:1"):
                active = reply == "INICIAR:1"
                if active != self.iniciar:
                    # Preserva a troca mesmo se 0 e 1 chegarem na mesma leitura.
                    self.activation_changed = True
                    if not active and self.last_command is not None:
                        self.last_command = "s"
                self.iniciar = active
                if not active and expected in ("CMD_OK:a", "CMD_OK:w", "CMD_OK:d", "HB_OK"):
                    return False
                continue
            if reply == "CAPS:HEARTBEAT":
                self.heartbeat_supported = True
                continue
            if reply == expected:
                self._record(evento="serial_confirmacao", esperado=expected,
                             espera_ms=(time.monotonic() - started) * 1000)
                return True
            if reply.startswith("CONFIG_OK:"):
                raise RuntimeError(f"ESP32 confirmou outra configuracao: {reply}")
            if expected == "CONFIG_REQUIRED" and reply in ("READY", "ARMING"):
                return True
            if reply.startswith("ERROR:"):
                raise RuntimeError(f"ESP32: {reply}")
            if reply == "TIMEOUT:s":
                self.last_command = "s"
                self._record(evento="watchdog_parou_motores", comando="s")
                continue
            if reply in ("READY", "ARMING", "CONFIG_REQUIRED") and expected not in ("READY", "CONFIG_REQUIRED") and self.last_command is not None:
                raise RuntimeError("ESP32 reiniciou durante o reconhecimento")
        if expected is not None:
            raise TimeoutError(f"ESP32 nao confirmou {expected!r} em {timeout:g} segundos")

    def poll(self):
        try:
            self._wait_for(None, 0)
        except BaseException:
            self.failed = True
            self._emergency_stop()
            raise

    def _emergency_stop(self):
        try:
            self._write(b"s\n")
        except Exception:
            pass  # O watchdog do firmware cobre a perda completa da serial.

    def send(self, command, force=False, valid_until=None):
        if command not in ("a", "w", "d", "s"):
            raise ValueError("Comando serial deve ser a, w, d ou s")
        if self.failed and command != "s":
            raise RuntimeError("Comunicacao interrompida; reinicie o reconhecimento")
        self.poll()
        if command != "s" and valid_until is not None and time.monotonic() >= valid_until:
            command, force = "s", True
        if command != "s" and (not self.iniciar or self.activation_changed):
            return False
        unchanged = command == self.last_command and not force
        if unchanged and time.monotonic() - self.last_sent_at < self.HEARTBEAT_INTERVAL:
            return False
        # O controlador independente so renova decisoes dentro de valid_until;
        # heartbeat nao estende a validade da imagem que autorizou o movimento.
        heartbeat = unchanged and self.heartbeat_supported
        if unchanged and command == "s" and not heartbeat:
            return False
        wire_command = "h" if heartbeat else command
        expected = "HB_OK" if heartbeat else f"CMD_OK:{command}"
        message = (wire_command + "\n").encode("ascii")
        try:
            if self._write(message) != len(message):
                raise OSError("Envio incompleto ao ESP32")
            timeout = self.COMMAND_ACK_TIMEOUT if self.configured else self.ACK_TIMEOUT
            if command != "s" and valid_until is not None:
                timeout = min(timeout, max(0.0, valid_until - time.monotonic()))
            try:
                acknowledged = self._wait_for(expected, timeout)
            except TimeoutError:
                if not self.configured:
                    raise
                # ACK ausente nao significa que o movimento nao foi executado.
                # Solicita parada e deixa o proximo ciclo tentar a decisao atual.
                self.last_command = "s"
                self.last_sent_at = 0.0
                self._emergency_stop()
                self._record(evento="serial_confirmacao_ausente", esperado=expected,
                             comando="s", espera_maxima_s=timeout)
                return False
            if acknowledged is False:
                self.last_command = "s"
                self._emergency_stop()
                return False
        except BaseException:
            self.failed = True
            self._emergency_stop()
            raise
        self.last_command = command
        self.last_sent_at = time.monotonic()
        return not unchanged

    def close(self):
        try:
            self.send("s", force=True)
        finally:
            self.connection.close()

"""UART sem espera por ACK de movimento. Usar em uma única thread de controle."""
import os
import threading
import time

from .operating_state import RecognitionGate


class SerialProtocol:
    BAUD = 115200
    STARTUP_TIMEOUT_S = 8.0
    MAX_LINE_BYTES = 128
    MAX_READ_BYTES = 4096

    def __init__(self, port, output="motors", *, serial_factory=None,
                 clock=time.monotonic):
        if output not in ("motors", "oled"):
            raise ValueError("Saída deve ser motors ou oled")
        if serial_factory is None:
            import serial
            serial_factory = serial.Serial
        self._owner = threading.get_ident()
        self._clock = clock
        self.gate = RecognitionGate()
        self.ready = False
        self.closed = False
        self.failed = False
        self.last_ack = None  # Diagnóstico; não autoriza nem prolonga movimentos.
        self._confirmed = False
        self._reported_active = False
        self._buffer = bytearray()
        self._discarding = False
        self._configuration = f"{'MOTORES' if output == 'motors' else 'OLED'}:1"
        # Exclusão via flock existe no backend POSIX; Windows usa a abertura
        # exclusiva nativa da porta COM pelo PySerial.
        options = {"timeout": 0, "write_timeout": .1}
        if os.name == 'posix':
            options['exclusive'] = True
        self._connection = serial_factory(port, self.BAUD, **options)
        self._deadline = clock() + self.STARTUP_TIMEOUT_S
        try:
            self._connection.reset_input_buffer()
            self._write("s")
            self._write(f"CONFIG:{self._configuration}")
        except Exception:
            self._abort()
            self._connection.close()
            self.closed = True
            raise

    def _check_owner(self):
        if threading.get_ident() != self._owner:
            raise RuntimeError("A UART deve ser usada somente pela thread que a abriu")
        if self.closed:
            raise RuntimeError("Porta serial fechada")
        if self.failed:
            raise RuntimeError("Comunicação serial indisponível")

    def _write(self, line):
        message = (line + "\n").encode("ascii")
        if self._connection.write(message) != len(message):
            raise OSError("Escrita serial incompleta")

    def _abort(self):
        self.failed = True
        self.ready = False
        self.gate.update(False)
        try:
            self._write("s")
        except Exception:
            pass  # Se a UART falhar, a parada depende do watchdog da ESP32.

    def _handle(self, line):
        if line.startswith("ERROR:"):
            raise RuntimeError(f"ESP32: {line}")
        if line == "CONFIG_REQUIRED":
            if self.ready:
                raise RuntimeError("ESP32 reiniciou durante a operação")
            # A abertura da porta pode reiniciar a placa e perder o envio inicial.
            # Responde ao pedido explícito, sem renovar o prazo de inicialização.
            self._confirmed = False
            self._reported_active = False
            self._write(f"CONFIG:{self._configuration}")
        elif line.startswith("CONFIG_OK:"):
            if line != f"CONFIG_OK:{self._configuration}":
                raise RuntimeError(f"Configuração diferente da solicitada: {line}")
            self._confirmed = True
        elif line in ("READY", "ARMING"):
            if self.ready and line == "ARMING":
                raise RuntimeError("ESP32 reiniciou durante a operação")
            if line == "READY" and self._confirmed:
                self.ready = True
                self.gate.update(self._reported_active)
        elif line in ("INICIAR:0", "INICIAR:1"):
            if not self._confirmed:
                return  # Estado anterior à configuração não autoriza movimento.
            self._reported_active = line == "INICIAR:1"
            if self.ready:
                changed = self.gate.update(self._reported_active)
                if changed and not self._reported_active:
                    self._write("s")
        elif line in ("CMD_OK:a", "CMD_OK:w", "CMD_OK:d", "CMD_OK:s"):
            self.last_ack = line[-1]
        # TIMEOUT:s e linhas desconhecidas são diagnósticos, não novas janelas.

    def poll(self):
        """Lê apenas bytes disponíveis. Retorna linhas para o futuro log/UI."""
        self._check_owner()
        lines = []
        try:
            data = self._connection.read(min(self._connection.in_waiting, self.MAX_READ_BYTES))
            for byte in data:
                if byte == 10:
                    if not self._discarding:
                        try:
                            line = self._buffer.decode("ascii").rstrip("\r")
                        except UnicodeDecodeError:
                            line = ""
                        if line:
                            lines.append(line)
                            self._handle(line)
                    self._buffer.clear()
                    self._discarding = False
                elif not self._discarding:
                    if len(self._buffer) >= self.MAX_LINE_BYTES:
                        self._buffer.clear()
                        self._discarding = True
                    else:
                        self._buffer.append(byte)
            if not self.ready and self._clock() >= self._deadline:
                raise TimeoutError("ESP32 não concluiu configuração e READY em 8 segundos")
        except Exception:
            self._abort()
            raise
        return lines

    def send(self, command, *, activation_id=None, valid_until=None):
        """Envia sem esperar CMD_OK. Movimento exige a janela da decisão."""
        self._check_owner()
        if command not in ("a", "w", "d", "s"):
            raise ValueError("Comando deve ser a, w, d ou s")
        if command != "s" and activation_id is None:
            raise ValueError("Movimento exige o identificador da janela da detecção")
        self.poll()
        if command != "s" and valid_until is not None and self._clock() >= valid_until:
            command = "s"
        if command != "s" and (not self.ready or not self.gate.movement_allowed
                               or activation_id != self.gate.activation_id):
            return False
        try:
            self._write(command)
        except Exception:
            self._abort()
            raise
        return True

    def close(self):
        if threading.get_ident() != self._owner:
            raise RuntimeError("A UART deve ser fechada pela thread que a abriu")
        if self.closed:
            return
        try:
            self._write("s")  # Sem espera por confirmação, inclusive ao sair.
        finally:
            self.ready = False
            self.gate.update(False)
            self.closed = True
            self._connection.close()

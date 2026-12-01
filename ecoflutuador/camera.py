"""Captura independente da UART; mantém somente o frame mais recente."""
from dataclasses import dataclass
from threading import Event, Lock, Thread
import time


@dataclass(frozen=True)
class Frame:
    sequence: int
    captured_at: float
    image: object


class Camera:
    def __init__(self, settings):
        self.settings = settings
        self._stop = Event()
        self._lock = Lock()
        self._frame = None
        self._error = None
        self._thread = Thread(target=self._capture, name="camera", daemon=True)
        self._thread.start()

    def _capture(self):
        capture = None
        try:
            import cv2
            capture = cv2.VideoCapture(self.settings["device_index"])
            if not capture.isOpened():
                raise RuntimeError("Não foi possível abrir a câmera")
            for setting, prop in (("width", cv2.CAP_PROP_FRAME_WIDTH),
                                  ("height", cv2.CAP_PROP_FRAME_HEIGHT),
                                  ("fps", cv2.CAP_PROP_FPS)):
                capture.set(prop, self.settings[setting])
            sequence = 0
            while not self._stop.is_set():
                ok, image = capture.read()
                with self._lock:
                    if ok and image is not None:
                        sequence += 1
                        self._frame = Frame(sequence, time.monotonic(), image)
                    else:
                        self._frame = None  # Ausência de frame não encerra o programa.
                self._stop.wait(1 / self.settings["fps"])
        except Exception as error:
            with self._lock:
                self._error = error
        finally:
            if capture is not None:
                capture.release()

    def latest(self):
        with self._lock:
            if self._error is not None:
                raise RuntimeError(f"Falha da câmera: {self._error}") from self._error
            return self._frame

    def close(self):
        self._stop.set()
        self._thread.join(timeout=2)
        if self._thread.is_alive():
            raise RuntimeError("O driver da câmera não encerrou a captura em 2 segundos")

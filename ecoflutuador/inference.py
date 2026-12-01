"""Um processo de inferencia; uma imagem por vez, sem supervisor de reinicio."""
from dataclasses import dataclass
import multiprocessing as mp
from queue import Empty, Full
import time

from .detection.factory import create_detector, detect_frame


@dataclass(frozen=True)
class InferenceResult:
    sequence: int | tuple[int, int]
    captured_at: float
    completed_at: float
    width: int
    height: int
    detections: list
    inference_ms: float


def inference_process(config, requests, responses):
    try:
        detector = create_detector(config)
        responses.put(("ready", None))
        while True:
            task = requests.get()
            if task is None:
                return
            sequence, captured_at, frame = task
            started = time.monotonic()
            detections = detect_frame(detector, frame, config)
            completed = time.monotonic()
            responses.put(("result", InferenceResult(
                sequence, captured_at, completed, frame.shape[1], frame.shape[0],
                detections, (completed - started) * 1000)))
    except Exception as error:
        responses.put(("error", f"{type(error).__name__}: {error}"))


class InferenceWorker:
    def __init__(self, config, log, target=inference_process):
        self.config, self.log, self.target = config, log, target
        self.context = mp.get_context("spawn")
        self.process = None
        self.ready = False
        self.busy = False
        self.next_inference = 0.0
        self.last_sequence = None
        self.closed = False

    def _start(self, now):
        self.requests = self.context.Queue(maxsize=1)
        self.responses = self.context.Queue(maxsize=2)
        self.process = self.context.Process(target=self.target,
                                            args=(self.config, self.requests, self.responses), daemon=True)
        self.process.start()
        self.started = now
        self.ready = self.busy = False
        self.log.record(evento="inferencia_iniciando", pid=self.process.pid)

    def _dispose(self):
        if self.process is None:
            return
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=1)
        if self.process.is_alive():
            self.process.kill()
        if self.process.pid is not None:
            self.process.join(timeout=1)
        self.process.close()
        for queue in (self.requests, self.responses):
            queue.cancel_join_thread()
            queue.close()
        self.process = None
        self.ready = self.busy = False

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        if self.closed:
            return None
        if self.process is None:
            self._start(now)
            return None
        result = None
        try:
            while True:
                kind, payload = self.responses.get_nowait()
                if kind == "error":
                    raise RuntimeError(f"Falha do modelo: {payload}")
                if kind == "ready":
                    self.ready = True
                    self.log.record(evento="inferencia_pronta")
                if kind == "result":
                    self.busy = False
                    result = payload
        except Empty:
            pass
        if not self.process.is_alive():
            raise RuntimeError("Processo do modelo encerrou")
        return result

    def submit(self, packet, now=None):
        now = time.monotonic() if now is None else now
        if self.closed or not self.ready or self.busy or now < self.next_inference:
            return False
        if packet[0] == self.last_sequence:
            return False
        try:
            self.requests.put_nowait(packet)
        except Full:
            return False
        self.last_sequence = packet[0]
        self.busy = True
        self.submitted_at = now
        self.next_inference = now + self.config["detection_interval_ms"] / 1000
        return True

    def close(self):
        self.closed = True
        self._dispose()

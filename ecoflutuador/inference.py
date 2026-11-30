"""Inferencia isolada e reiniciavel, com uma unica imagem em processamento."""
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
        self.settings = config["runtime"]
        self.context = mp.get_context("spawn")
        self.process = None
        self.ready = False
        self.busy = False
        self.next_start = 0.0
        self.retry_delay = self.settings["retry_initial_s"]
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

    def _failure(self, reason, now):
        self.log.record(evento="inferencia_falha", mensagem=reason, nova_tentativa_s=self.retry_delay)
        self._dispose()
        self.next_start = now + self.retry_delay
        self.retry_delay = min(self.settings["retry_max_s"], self.retry_delay * 2)

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        if self.closed:
            return None
        if self.process is None:
            if now >= self.next_start:
                try:
                    self._start(now)
                except Exception as error:
                    self._failure(str(error), now)
            return None
        result = None
        try:
            while True:
                kind, payload = self.responses.get_nowait()
                if kind == "error":
                    self._failure(payload, now)
                    return None
                if kind == "ready":
                    self.ready = True
                    self.log.record(evento="inferencia_pronta")
                if kind == "result":
                    self.busy = False
                    self.retry_delay = self.settings["retry_initial_s"]
                    result = payload
        except Empty:
            pass
        if not self.process.is_alive():
            self._failure("Processo de inferencia terminou", now)
            return None
        limit = self.settings["inference_timeout_s"] if self.ready else self.settings["model_start_timeout_s"]
        reference = self.submitted_at if self.ready and self.busy else self.started
        if (not self.ready or self.busy) and now - reference >= limit:
            self._failure("Tempo limite da inferencia" if self.ready else "Tempo limite ao carregar modelo", now)
            return None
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

"""Um processo, uma imagem em processamento, sem supervisor de reinícios."""
from dataclasses import dataclass, replace
import multiprocessing as mp
from queue import Empty, Full
import time

from .camera import Frame
from .detection.factory import create_detector


@dataclass(frozen=True)
class Result:
    activation_id: int
    frame: Frame
    completed_at: float
    detections: list


def inference_process(config, requests, responses):
    try:
        import cv2
        cv2.setNumThreads(1)  # Não disputar todos os núcleos com o controle.
        detector = create_detector(config)
        responses.put(('ready', None))
        while True:
            activation_id, frame = requests.get()
            detections = detector.detect(frame.image)
            responses.put(('result', Result(activation_id, replace(frame, image=None), time.monotonic(), detections)))
    except Exception as error:
        responses.put(('error', f'{type(error).__name__}: {error}'))


class InferenceWorker:
    def __init__(self, config, *, target=inference_process):
        self.config, self.target = config, target
        self.process = None
        self.ready = self.busy = False
        self.next_submit = 0.0
        self.last_frame = None
        self._submitted_frame = None
        self.closed = False

    def start(self):
        if self.process is not None or self.closed:
            return
        context = mp.get_context('spawn')
        self.requests = context.Queue(maxsize=1)
        self.responses = context.Queue(maxsize=2)
        self.process = context.Process(target=self.target,
                                       args=(self.config, self.requests, self.responses), daemon=True)
        self.process.start()

    def poll(self):
        if self.process is None or self.closed:
            return None
        result = None
        try:
            while True:
                kind, payload = self.responses.get_nowait()
                if kind == 'ready':
                    self.ready = True
                elif kind == 'result':
                    self.busy = False
                    result = replace(payload, frame=self._submitted_frame)
                    self._submitted_frame = None
                elif kind == 'error':
                    raise RuntimeError(f'Falha do modelo: {payload}')
        except Empty:
            pass
        if not self.process.is_alive():
            raise RuntimeError('Processo de inferência encerrou')
        return result

    def submit(self, frame, activation_id, now=None):
        now = time.monotonic() if now is None else now
        if (self.closed or not self.ready or self.busy or frame is None
                or now < self.next_submit or frame.sequence == self.last_frame):
            return False
        try:
            self.requests.put_nowait((activation_id, frame))
        except Full:
            return False
        self._submitted_frame = frame
        self.busy = True
        self.last_frame = frame.sequence
        self.next_submit = now + self.config['detection_interval_ms'] / 1000
        return True

    def close(self):
        self.closed = True
        if self.process is None:
            return
        if self.process.is_alive():
            self.process.terminate()
        self.process.join(timeout=1)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=1)
        self.process.close()
        for queue in (self.requests, self.responses):
            queue.cancel_join_thread()
            queue.close()
        self.process = None


class Recognition:
    """Conecta os snapshots ao worker e rejeita resultados de outra janela."""
    def __init__(self, config, worker=None):
        self.worker = worker if worker is not None else InferenceWorker(config)
        self.result = None

    def step(self, snapshot):
        active = snapshot.ready and snapshot.state == 'reconhecimento_ativo'
        if not active or (self.result is not None and self.result.activation_id != snapshot.activation_id):
            self.result = None
        if active:
            self.worker.start()
        result = self.worker.poll()
        if active and result is not None and result.activation_id == snapshot.activation_id:
            self.result = result
        if active:
            self.worker.submit(snapshot.recognition_frame, snapshot.activation_id)
        return self.result

    def close(self):
        self.worker.close()

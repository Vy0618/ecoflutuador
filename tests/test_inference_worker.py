from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import load_config
from ecoflutuador.inference import InferenceResult, InferenceWorker


# Top-level entry points are spawn-compatible, like the production worker.
def echo_process(config, requests, responses):
    responses.put(("ready", None))
    while True:
        seq, captured, frame = requests.get()
        time.sleep(.03)
        responses.put(("result", InferenceResult(seq, captured, time.monotonic(),
                       frame.shape[1], frame.shape[0], [], 30)))


def hang_once(config, requests, responses):
    marker = Path(config["test_marker"])
    if marker.exists():
        echo_process(config, requests, responses)
    else:
        marker.touch()
        responses.put(("ready", None))
        requests.get()
        time.sleep(60)


def fail_once(config, requests, responses):
    marker = Path(config["test_marker"])
    if marker.exists():
        echo_process(config, requests, responses)
    else:
        marker.touch()
        responses.put(("error", "falha simulada do modelo"))


class InferenceWorkerTests(unittest.TestCase):
    def make_worker(self, target, marker=None):
        config = load_config()
        config["runtime"].update(inference_timeout_s=.3, model_start_timeout_s=5,
                                 retry_initial_s=.02, retry_max_s=.05)
        config["detection_interval_ms"] = 1
        config["test_marker"] = str(marker)
        worker = InferenceWorker(config, Mock(), target=target)
        self.addCleanup(worker.close)
        return worker

    def wait_for(self, worker, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = worker.poll()
            if condition(result):
                return result
            time.sleep(.01)
        self.fail("Worker nao atingiu o estado esperado")

    def test_bounded_submission_preserves_capture_timestamp_and_dimensions(self):
        worker = self.make_worker(echo_process)
        self.wait_for(worker, lambda _: worker.ready)
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        captured = time.monotonic()
        self.assertTrue(worker.submit((1, captured, frame)))
        for seq in range(2, 20):
            self.assertFalse(worker.submit((seq, captured, frame)))
        result = self.wait_for(worker, lambda result: result is not None)
        self.assertEqual((result.sequence, result.captured_at, result.width, result.height),
                         (1, captured, 320, 240))
        self.assertFalse(worker.submit((1, captured, frame)))
        self.assertTrue(worker.submit((20, time.monotonic(), frame)))
        result = self.wait_for(worker, lambda result: result is not None)
        self.assertEqual(result.sequence, 20)

    def test_stalled_process_is_terminated_and_restarted(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = self.make_worker(hang_once, Path(folder) / "first")
            self.wait_for(worker, lambda _: worker.ready)
            old_process = worker.process
            old_pid = old_process.pid
            worker.submit((1, time.monotonic(), np.zeros((10, 10, 3), dtype=np.uint8)))
            self.wait_for(worker, lambda _: worker.ready and worker.process.pid != old_pid)
            self.assertTrue(worker.submit((2, time.monotonic(), np.zeros((10, 10, 3), dtype=np.uint8))))
            self.assertEqual(self.wait_for(worker, lambda r: r is not None).sequence, 2)
            self.assertTrue(any(c.kwargs.get("evento") == "inferencia_falha"
                                for c in worker.log.record.call_args_list))
            worker.close()
            self.assertIsNone(worker.process)

    def test_initialization_error_recovers_without_user_action(self):
        with tempfile.TemporaryDirectory() as folder:
            worker = self.make_worker(fail_once, Path(folder) / "first")
            self.wait_for(worker, lambda _: worker.ready)
            errors = [c.kwargs for c in worker.log.record.call_args_list
                      if c.kwargs.get("evento") == "inferencia_falha"]
            self.assertTrue(errors)
            worker.close()
            self.assertIsNone(worker.poll())
            self.assertFalse(worker.submit((1, time.monotonic(), np.zeros((2, 2, 3)))))

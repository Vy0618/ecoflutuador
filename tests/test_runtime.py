from pathlib import Path
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import load_config
from ecoflutuador.runtime import run_live
from ecoflutuador.inference import InferenceResult
from ecoflutuador.detection.types import Detection
from test_esp32_link import FakeSerial


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.args = SimpleNamespace(serial_port="test", output="motors", ultrasonic=None,
                                    duration=.15, display=True)
        self.log = Mock()
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.camera = Mock()
        self.camera.latest.side_effect = lambda: (int(time.monotonic()*10000), time.monotonic(), self.frame)
        self.worker = Mock()
        self.worker.poll.return_value = None
        self.gui = {name: Mock() for name in ("imshow", "waitKey", "getWindowProperty", "putText")}
        self.gui["waitKey"].return_value = -1
        self.gui["getWindowProperty"].return_value = 1

    def run_live(self, serial_effect=None, control=None):
        with patch("ecoflutuador.runtime.LatestFrameCamera", return_value=self.camera), \
             patch("ecoflutuador.runtime.WebcamConfig.open_camera"), \
             patch("ecoflutuador.runtime.InferenceWorker", return_value=self.worker), \
             patch("serial.Serial", side_effect=(lambda *a, **k: serial_effect) if serial_effect else OSError("UART desconectada")), \
             patch.multiple("cv2", **self.gui):
            if control:
                with patch("ecoflutuador.runtime.AutonomousControl", return_value=control):
                    run_live(self.config, self.args, self.log, lambda frame, *a: frame.copy(), "test")
            else:
                run_live(self.config, self.args, self.log, lambda frame, *a: frame.copy(), "test")

    def test_disconnected_serial_does_not_start_recognition(self):
        self.worker.poll.side_effect = lambda: InferenceResult(
            1, time.monotonic(), time.monotonic(), 640, 480,
            [Detection("bottle", .9, (20, 20, 60, 60))], 10)
        self.run_live()
        self.assertGreater(self.gui["imshow"].call_count, 1)
        events = [c.kwargs for c in self.log.record.call_args_list]
        self.assertTrue(any(e.get("evento") == "serial_falha" for e in events))
        self.assertFalse(any(e.get("evento") == "inferencia_concluida" for e in events))
        self.worker.poll.assert_not_called()
        self.worker.submit.assert_not_called()
        self.worker.close.assert_called_once()
        self.camera.close.assert_called_once()

    def test_video_remains_responsive_when_inference_has_no_result(self):
        self.args.duration = .4
        self.run_live(serial_effect=FakeSerial(iniciar=True))
        self.assertGreater(self.gui["imshow"].call_count, 1)
        self.assertGreater(self.worker.submit.call_count, 1)

    def test_sensor_wait_has_no_boxes_or_inference(self):
        annotate = Mock(side_effect=lambda frame, *args: frame.copy())
        with patch("ecoflutuador.runtime.LatestFrameCamera", return_value=self.camera), \
             patch("ecoflutuador.runtime.WebcamConfig.open_camera"), \
             patch("ecoflutuador.runtime.InferenceWorker", return_value=self.worker), \
             patch("serial.Serial", return_value=FakeSerial(iniciar=False)), \
             patch.multiple("cv2", **self.gui):
            run_live(self.config, self.args, self.log, annotate, "test")
        self.worker.poll.assert_not_called()
        self.worker.submit.assert_not_called()
        self.assertTrue(annotate.call_count)
        self.assertTrue(all(not call.args[1] for call in annotate.call_args_list))

    def test_camera_reopens_after_read_error(self):
        self.args.duration = .2
        self.args.display = False
        self.config["runtime"].update(retry_initial_s=.01, retry_max_s=.02)
        self.camera.latest.side_effect = [RuntimeError("camera perdida")] + [
            (i, time.monotonic(), self.frame) for i in range(30)]
        self.run_live()
        self.assertGreaterEqual(self.camera.close.call_count, 2)
        events = [c.kwargs.get("evento") for c in self.log.record.call_args_list]
        self.assertIn("camera_falha", events)
        self.assertGreaterEqual(events.count("camera_conectada"), 2)
        self.gui["imshow"].assert_not_called()

    def test_shutdown_failure_still_closes_worker_and_camera(self):
        control = Mock()
        control.recognition_state.return_value = (False, 0, 0)
        control.close.side_effect = RuntimeError("sem confirmacao de parada")
        self.args.display = False
        with self.assertRaisesRegex(RuntimeError, "confirmacao"):
            self.run_live(control=control)
        self.worker.close.assert_called_once()
        self.camera.close.assert_called_once()

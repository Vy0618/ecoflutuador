"""Contrato comum, execução isolada e autorização por janela."""
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ecoflutuador.configuration import load_config
from ecoflutuador.camera import Frame
from ecoflutuador.runtime import Snapshot
from ecoflutuador.detection.factory import create_detector
from ecoflutuador.detection.types import Detection
from ecoflutuador.inference import Recognition, InferenceWorker, Result


def fake_process(config, requests, responses):
    responses.put(('ready', None))
    while True:
        epoch, frame = requests.get()
        time.sleep(.05)
        responses.put(('result', Result(epoch, frame, time.monotonic(), [])))


class Stage6Tests(unittest.TestCase):
    def test_waiting_never_starts_detector_and_old_results_are_discarded(self):
        worker = Mock()
        worker.poll.return_value = None
        recognition = Recognition(load_config(), worker)
        waiting = Snapshot('aguardando_ultrassom', True, 0, None, None)
        self.assertIsNone(recognition.step(waiting))
        worker.start.assert_not_called()
        worker.submit.assert_not_called()
        frame = Frame(1, 1., object())
        active = Snapshot('reconhecimento_ativo', True, 1, frame, frame)
        recognition.step(active)
        worker.start.assert_called_once()
        worker.submit.assert_called_once_with(frame, 1)
        worker.poll.return_value = Result(1, frame, 2., [Detection('bottle', .9, (1, 2, 3, 4))])
        self.assertIsNotNone(recognition.step(active))
        new_window = Snapshot('reconhecimento_ativo', True, 2, frame, None)
        self.assertIsNone(recognition.step(new_window))
        self.assertIsNone(recognition.step(waiting))

    def test_ssd_conversion_filtering_and_empty_frame(self):
        config = load_config()
        fake = Mock()
        labels = Path(config['ssd_mobilenet']['labels_path']).read_text().splitlines()
        bottle = labels.index('bottle') + 1
        fake.detect.return_value = (np.array([bottle, 1]), np.array([.9, .99]),
                                    np.array([[10, 20, 40, 50], [0, 0, 20, 20]]))
        with patch('cv2.dnn_DetectionModel', return_value=fake):
            detector = create_detector(config)
        found = detector.detect(np.zeros((100, 200, 3), dtype=np.uint8))
        self.assertEqual(found, [Detection('bottle', .9, (10, 20, 50, 70))])
        fake.detect.return_value = ((), (), ())
        self.assertEqual(detector.detect(np.zeros((100, 200, 3), dtype=np.uint8)), [])
        fake.setInputSize.assert_called_once_with(320, 320)

    def test_yolo_restores_letterbox_coordinates_to_original_frame(self):
        config = load_config(detector='yolo')
        fake = Mock()
        labels = Path(config['yolo']['labels_path']).read_text().splitlines()
        fake.forward.return_value = np.array([[[50, 100, 100, 150, .9, labels.index('bottle')]]])
        with patch('cv2.dnn.readNetFromONNX', return_value=fake):
            detector = create_detector(config)
        result = detector.detect(np.zeros((320, 640, 3), dtype=np.uint8))
        self.assertEqual(result[0].bbox, (100, 40, 200, 140))
        self.assertIsInstance(result[0], Detection)

    def test_worker_single_process_one_frame_at_a_time_without_restarts(self):
        worker = InferenceWorker(load_config(), target=fake_process)
        try:
            worker.start()
            process = worker.process
            worker.start()
            self.assertIs(worker.process, process)
            deadline = time.monotonic() + 5
            while not worker.ready and time.monotonic() < deadline:
                worker.poll()
                time.sleep(.01)
            self.assertTrue(worker.ready)
            frame = Frame(1, time.monotonic(), np.zeros((10, 10, 3), dtype=np.uint8))
            self.assertTrue(worker.submit(frame, 3))
            self.assertFalse(worker.submit(Frame(2, frame.captured_at, frame.image), 3))
            result = None
            while result is None and time.monotonic() < deadline:
                result = worker.poll()
                time.sleep(.01)
            self.assertIsNotNone(result)
            self.assertEqual(result.activation_id, 3)
            self.assertEqual(result.detections, [])
            self.assertFalse(worker.submit(frame, 3, now=time.monotonic() + 1))
            self.assertTrue(process.is_alive())
        finally:
            worker.close()

    def test_real_models_load_and_run_without_cuda(self):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        for name in ('ssd_mobilenet', 'yolo'):
            with self.subTest(detector=name):
                detections = create_detector(load_config(detector=name)).detect(frame)
                self.assertIsInstance(detections, list)
                self.assertTrue(all(isinstance(d, Detection) for d in detections))


if __name__ == '__main__':
    unittest.main()

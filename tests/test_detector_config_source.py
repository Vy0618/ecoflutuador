"""Confere o caminho JSON -> fabrica -> inferencia, com valores nao padrao."""
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import CONFIG_FILE, load_config
from ecoflutuador.detection.factory import create_detector
from ecoflutuador.inference import inference_process


class DetectorConfigSourceTests(unittest.TestCase):
    def profile(self, directory, backend):
        profile = json.loads(CONFIG_FILE.read_text())
        profile['detector'] = backend
        for key in ('model_path', 'config_path', 'labels_path'):
            profile['ssd_mobilenet'][key] = str(ROOT / profile['ssd_mobilenet'][key])
        profile['yolo']['model_path'] = str(ROOT / profile['yolo']['model_path'])
        profile['ssd_mobilenet'].update(confidence_threshold=.73, input_width=416,
                                       input_height=288, detection_types=['cell phone'])
        profile['yolo'].update(confidence_threshold=.67, image_size=416, device='cpu',
                              detection_types=['plastic'])
        path = Path(directory) / 'custom.json'
        path.write_text(json.dumps(profile))
        return path

    def test_ssd_uses_custom_json_values(self):
        with tempfile.TemporaryDirectory() as folder:
            config = load_config(self.profile(folder, 'ssd_mobilenet'))
            with patch('ecoflutuador.detection.factory.SsdMobileNetDetector') as constructor:
                create_detector(config)
            model = config['ssd_mobilenet']
            constructor.assert_called_once_with(
                model_path=model['model_path'], config_path=model['config_path'],
                labels_path=model['labels_path'], confidence_threshold=.73,
                input_width=416, input_height=288, allowed_classes=['cell phone'])

    def test_yolo_predict_uses_custom_json_values(self):
        model = Mock(names={0: 'bottle', 1: 'plastic'})
        model.predict.return_value = [SimpleNamespace(boxes=[])]
        loader = Mock(return_value=model)
        with tempfile.TemporaryDirectory() as folder, \
             patch.dict(sys.modules, {'ultralytics': SimpleNamespace(YOLO=loader)}):
            config = load_config(self.profile(folder, 'yolo'))
            detector = create_detector(config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            detector.detect(frame)
            loader.assert_called_once_with(config['yolo']['model_path'])
            model.predict.assert_called_once_with(source=frame, conf=.67, imgsz=416,
                                                  device='cpu', verbose=False)
            self.assertEqual(detector.allowed_classes, {'plastic'})

    def test_worker_uses_received_profile_on_each_start_not_default_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.profile(folder, 'yolo')
            config = load_config(path)
            path.unlink()  # Uma reinicializacao deve reutilizar o snapshot validado.
            for _ in range(2):
                requests, responses = Queue(), Queue()
                frame = np.zeros((10, 20, 3), dtype=np.uint8)
                requests.put((1, 123.0, frame))
                requests.put(None)
                with patch('ecoflutuador.inference.create_detector') as factory, \
                     patch('ecoflutuador.inference.detect_frame', return_value=[]) as detect:
                    inference_process(config, requests, responses)
                factory.assert_called_once_with(config)
                detect.assert_called_once_with(factory.return_value, frame, config)
                self.assertEqual(responses.get()[0], 'ready')
                self.assertEqual(responses.get()[0], 'result')

    def test_default_file_is_project_root_even_from_another_working_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'config.json').write_text('{"detector":"invalid"}')
            script = ('import sys; sys.path.insert(0, ' + repr(str(ROOT)) + '); '
                      'from config import CONFIG_FILE, load_config; '
                      'print(CONFIG_FILE); print(load_config()["detector"])')
            completed = subprocess.run([sys.executable, '-c', script], cwd=folder,
                                       capture_output=True, text=True, check=True)
            self.assertEqual(completed.stdout.splitlines(),
                             [str(CONFIG_FILE), json.loads(CONFIG_FILE.read_text())['detector']])

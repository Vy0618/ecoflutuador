"""Confere o caminho JSON -> fabrica -> inferencia, com valores nao padrao."""
import json
import importlib.util
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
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
        profile['yolo']['labels_path'] = str(ROOT / profile['yolo']['labels_path'])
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

    def test_yolo_onnx_uses_custom_json_values(self):
        net = Mock()
        net.forward.return_value = np.array([[[40, 45, 80, 90, .8, 4]]], dtype=np.float32)
        with tempfile.TemporaryDirectory() as folder, \
             patch('cv2.dnn.readNetFromONNX', return_value=net) as loader:
            config = load_config(self.profile(folder, 'yolo'))
            detector = create_detector(config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            self.assertEqual(detector.detect(frame)[0].class_name, 'plastic')
            loader.assert_called_once_with(config['yolo']['model_path'])
            self.assertEqual(net.setInput.call_args.args[0].shape, (1, 3, 416, 416))
            self.assertEqual(detector.confidence_threshold, .67)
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

    def test_motors_command_loads_navigation_from_json_with_explicit_ssd(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.profile(folder, 'yolo')
            profile = json.loads(path.read_text())
            profile['navigation']['target_hold_ms'] = 420
            path.write_text(json.dumps(profile))
            spec = importlib.util.spec_from_file_location('object_ident_entry', ROOT / 'object-ident.py')
            entry = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(entry)
            argv = ['object-ident.py', '--config', str(path), '--detector', 'ssd_mobilenet',
                    '--serial-port', '/dev/ttyAMA0', '--output', 'motors', '--no-display']
            with patch.object(sys, 'argv', argv), patch.object(entry, 'run_live') as run_live, \
                 patch.object(entry, 'CommandLog'):
                self.assertEqual(entry.main(), 0)
            config, args = run_live.call_args.args[:2]
            self.assertEqual(config['detector'], 'ssd_mobilenet')
            self.assertEqual(config['navigation']['target_hold_ms'], 420)
            self.assertEqual((args.serial_port, args.output), ('/dev/ttyAMA0', 'motors'))

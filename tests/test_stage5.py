"""Configuração e coordenação da nova versão, sem acessar hardware."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from threading import Event
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ecoflutuador.configuration import load_config
from ecoflutuador.camera import Camera, Frame
from ecoflutuador.runtime import Coordinator, run
from ecoflutuador.serial_protocol import SerialProtocol
from test_serial_protocol import Transport


class ConfigurationTests(unittest.TestCase):
    def test_both_profiles_use_existing_files_in_models(self):
        for detector in ('ssd_mobilenet', 'yolo'):
            config = load_config(detector=detector)
            profile = config[detector]
            for key in ('model_path', 'labels_path'):
                self.assertTrue(Path(profile[key]).is_file())
                self.assertTrue(Path(profile[key]).is_relative_to(ROOT / 'models'))

    def test_cli_works_from_another_directory_without_opening_hardware(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, str(ROOT / 'object-ident.py'),
                                     '--detector', 'yolo', '--no-display', '--check-config'],
                                    cwd=directory, capture_output=True, text=True, check=True)
        config = json.loads(result.stdout)
        self.assertEqual(config['config_file'], str(ROOT / 'config.json'))
        self.assertEqual(config['detector'], 'yolo')
        self.assertFalse(config['display']['enabled'])
        self.assertTrue(Path(config['yolo']['model_path']).is_file())

    def test_custom_json_relative_paths_and_explicit_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = load_config()
            for key in ('model_path', 'config_path', 'labels_path'):
                (base / key).touch()
                config['ssd_mobilenet'][key] = key
            config['yolo']['model_path'] = 'not-installed.onnx'
            config['serial'] = {'port': '/dev/custom', 'output': 'oled'}
            config['camera']['width'] = 800
            path = base / 'profile.json'
            path.write_text(json.dumps(config))
            loaded = load_config(path, serial_port='/dev/ttyAMA0', display=False)
            self.assertEqual(loaded['serial'], {'port': '/dev/ttyAMA0', 'output': 'oled'})
            self.assertEqual(loaded['camera']['width'], 800)
            self.assertEqual(loaded['ssd_mobilenet']['model_path'], str(base / 'model_path'))
            with self.assertRaises(FileNotFoundError):
                load_config(path, detector='yolo')

    def test_navigation_timeouts_are_required_positive_finite_and_bounded(self):
        for key, maximum in (('max_result_age_ms', 3000), ('target_hold_ms', 3000),
                             ('target_reacquire_ms', 30000)):
            for value in (0, -1, True, float('nan'), float('inf'), maximum + 1, '1000', None):
                with self.subTest(key=key, value=value), tempfile.TemporaryDirectory() as directory:
                    config = load_config()
                    if value is None:
                        del config['navigation'][key]
                    else:
                        config['navigation'][key] = value
                    path = Path(directory) / 'config.json'
                    path.write_text(json.dumps(config))
                    with self.assertRaises(ValueError):
                        load_config(path)

    def test_association_settings_validate_bounds_and_types(self):
        invalid = {
            'target_distance_growth_px_s': (-1, True, float('inf'), '90'),
            'target_distance_cap_px': (89, 0, float('nan')),
            'target_max_size_ratio': (1, 0, 11),
            'target_approach_size_ratio': (1.5, 11, True, float('nan')),
            'target_approach_growth_ms': (0, 3001, True, float('inf')),
            'target_ambiguity_margin': (-.1, 1.1, True),
            'horizontal_smoothing_ms': (-1, 501, True, float('nan'), '100'),
            'horizontal_max_lag_ratio': (-.01, .16, True, float('inf')),
        }
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value), tempfile.TemporaryDirectory() as directory:
                    config = load_config()
                    config['navigation'][key] = value
                    path = Path(directory) / 'config.json'
                    path.write_text(json.dumps(config))
                    with self.assertRaises(ValueError):
                        load_config(path)

    def test_invalid_control_interval_fails_before_hardware(self):
        config = load_config()
        config['runtime']['control_interval_s'] = 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, 'control_interval_s'):
                load_config(path)


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        self.config = load_config(display=False)
        self.transport = Transport()
        self.link = SerialProtocol('fake', serial_factory=lambda *a, **k: self.transport,
                                   clock=lambda: self.now)
        self.addCleanup(self.link.close)
        self.camera = Mock()
        self.camera.latest.return_value = None
        self.control = Coordinator(self.config, self.link, self.camera, clock=lambda: self.now)
        self.transport.rx.extend(b'CONFIG_OK:MOTORES:1\nREADY\nINICIAR:0\n')
        self.control.step()

    def test_waiting_does_not_release_frames_for_recognition(self):
        self.camera.latest.return_value = Frame(1, self.now, object())
        snapshot = self.control.step()
        self.assertIsNotNone(snapshot.preview)
        self.assertIsNone(snapshot.recognition_frame)
        self.assertEqual(snapshot.state, 'aguardando_ultrassom')

    def test_activation_only_releases_new_frames_once(self):
        self.camera.latest.return_value = Frame(1, self.now, object())
        self.now += 1
        self.transport.rx.extend(b'INICIAR:1\n')
        self.assertIsNone(self.control.step().recognition_frame)
        self.camera.latest.return_value = Frame(2, self.now, object())
        snapshot = self.control.step()
        self.assertIsNotNone(snapshot.recognition_frame)
        self.assertEqual(snapshot.activation_id, 1)
        self.assertIsNone(self.control.step().recognition_frame)

    def test_old_frames_rejected_after_expiry_and_reactivation(self):
        self.transport.rx.extend(b'INICIAR:1\n')
        self.control.step()
        self.camera.latest.return_value = Frame(1, self.now, object())
        self.now += 31
        self.transport.rx.extend(b'INICIAR:0\nINICIAR:1\n')
        snapshot = self.control.step()
        self.assertEqual(snapshot.activation_id, 2)
        self.assertIsNone(snapshot.recognition_frame)

    def test_missing_frames_and_acks_never_stop_the_loop_or_move_motors(self):
        self.transport.rx.extend(b'INICIAR:1\n')
        for _ in range(100):
            self.now += .1
            snapshot = self.control.step()
            self.assertIsNone(snapshot.recognition_frame)
        self.assertTrue(self.link.gate.recognition_enabled)
        self.assertGreater(self.transport.tx.count(b's\n'), 20)
        self.assertFalse(any(data in (b'w\n', b'a\n', b'd\n') for data in self.transport.tx))

    def test_run_closes_serial_before_camera_even_on_camera_error(self):
        order = []
        self.camera.latest.side_effect = RuntimeError('camera error')
        self.camera.close.side_effect = lambda: order.append('camera')
        original_close = self.link.close

        def close():
            order.append('serial')
            original_close()

        self.link.close = close
        with self.assertRaisesRegex(RuntimeError, 'camera error'):
            run(self.config, camera_factory=lambda settings: self.camera,
                link_factory=lambda *a, **k: self.link, clock=lambda: self.now)
        self.assertEqual(order, ['serial', 'camera'])
        self.assertTrue(self.transport.closed)
        self.assertEqual(self.transport.tx[-1], b's\n')

    def test_recognition_only_runs_without_serial_or_navigation(self):
        config = load_config(output='none', display=False)
        frame = Frame(1, self.now, object())
        self.camera.latest.return_value = frame
        serial = Mock(side_effect=AssertionError('Serial must not open'))

        def sleep(seconds):
            self.now += seconds

        with patch('ecoflutuador.runtime.Recognition') as recognition, patch(
                'ecoflutuador.runtime.Coordinator', side_effect=AssertionError('No navigation')):
            run(config, duration=.1, camera_factory=lambda settings: self.camera,
                link_factory=serial, clock=lambda: self.now, sleep=sleep,
                report=lambda message: None)
            snapshots = [call.args[0] for call in recognition.return_value.step.call_args_list]
            self.assertTrue(snapshots)
            self.assertTrue(all(s.ready and s.state == 'reconhecimento_ativo' for s in snapshots))
            self.assertTrue(all(s.recognition_frame is frame for s in snapshots))
            recognition.return_value.close.assert_called_once()
        serial.assert_not_called()
        self.camera.close.assert_called_once()

    def test_run_honors_duration_with_no_camera_frames(self):
        def sleep(seconds):
            self.now += seconds
        run(self.config, duration=.2, camera_factory=lambda settings: self.camera,
            link_factory=lambda *a, **k: self.link, clock=lambda: self.now,
            sleep=sleep, report=lambda message: None)
        self.assertTrue(self.transport.closed)
        self.camera.close.assert_called_once()


class CameraTests(unittest.TestCase):
    def test_missing_frame_is_not_fatal_and_driver_is_released(self):
        attempted = Event()
        capture = Mock()
        capture.isOpened.return_value = True

        def read():
            attempted.set()
            return False, None

        capture.read.side_effect = read
        cv2 = types.SimpleNamespace(VideoCapture=lambda index: capture,
                                    CAP_PROP_FRAME_WIDTH=3, CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_FPS=5)
        with patch.dict(sys.modules, cv2=cv2):
            camera = Camera(load_config()['camera'])
            try:
                self.assertTrue(attempted.wait(1))
                self.assertIsNone(camera.latest())
            finally:
                camera.close()
        capture.release.assert_called_once()


if __name__ == '__main__':
    unittest.main()

"""Entrada única e seleção de hardware sem abrir dispositivos reais."""
import contextlib
import io
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

from ecoflutuador.serial_protocol import SerialProtocol

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('object_ident', ROOT / 'object-ident.py')
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
main = entry.main


class CliTests(unittest.TestCase):
    def test_entry_works_outside_project_with_single_config(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, str(ROOT / 'object-ident.py'), '--check-config'],
                                    cwd=directory, capture_output=True, text=True, check=True)
        config = json.loads(result.stdout)
        self.assertEqual(config['config_file'], str(ROOT / 'config.json'))
        self.assertEqual(config['camera']['device_index'], 0)
        self.assertTrue(Path(config['ssd_mobilenet']['model_path']).is_file())

    def test_entry_passes_camera_and_usb_overrides_to_runtime(self):
        with patch('ecoflutuador.runtime.run') as run, contextlib.redirect_stdout(io.StringIO()):
            code = main(['--output', 'oled', '--serial-port', '/dev/ttyUSB0',
                         '--detector', 'yolo', '--camera-index', '1', '--diagnostics'])
        self.assertEqual(code, 0)
        config = run.call_args.args[0]
        self.assertEqual(config['serial'], {'output': 'oled', 'port': '/dev/ttyUSB0'})
        self.assertEqual(config['detector'], 'yolo')
        self.assertEqual(config['camera']['device_index'], 1)
        self.assertTrue(run.call_args.kwargs['diagnostics'])

    def test_camera_selection_from_json_reaches_runtime(self):
        from ecoflutuador.configuration import load_config
        config = load_config()
        config['camera']['device_index'] = 2
        config['serial']['output'] = 'none'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps(config))
            with patch('ecoflutuador.runtime.run') as run, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--config', str(path)]), 0)
        self.assertEqual(run.call_args.args[0]['camera']['device_index'], 2)
        self.assertEqual(run.call_args.args[0]['serial']['output'], 'none')

    def test_list_ports_does_not_load_config_or_runtime(self):
        port = types.SimpleNamespace(device='/dev/ttyUSB0', description='USB serial')
        with patch('serial.tools.list_ports.comports', return_value=[port]), \
                patch.object(entry, 'load_config') as load, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['--list-ports']), 0)
        load.assert_not_called()
        self.assertIn('/dev/ttyUSB0', output.getvalue())

    def test_windows_does_not_receive_posix_serial_option(self):
        factory = Mock()
        factory.return_value.write.side_effect = len
        with patch('ecoflutuador.serial_protocol.os.name', 'nt'):
            link = SerialProtocol('COM3', serial_factory=factory)
            link.close()
        self.assertNotIn('exclusive', factory.call_args.kwargs)


if __name__ == '__main__':
    unittest.main()

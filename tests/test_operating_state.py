"""Testes do passo 2, sem câmera, UART ou acionamento de motores."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ecoflutuador.operating_state import OperatingState, RecognitionGate


class OperatingStateTests(unittest.TestCase):
    def test_start_waits_with_recognition_and_movement_disabled(self):
        gate = RecognitionGate()
        self.assertEqual(gate.state, OperatingState.WAITING)
        self.assertFalse(gate.recognition_enabled)
        self.assertFalse(gate.movement_allowed)
        self.assertEqual(gate.activation_id, 0)

    def test_repeated_activation_does_not_create_another_window(self):
        gate = RecognitionGate()
        self.assertTrue(gate.update(True))
        self.assertTrue(gate.recognition_enabled)
        self.assertTrue(gate.movement_allowed)
        for _ in range(100):
            self.assertFalse(gate.update(True))
        self.assertEqual(gate.activation_id, 1)

    def test_expiry_disables_both_and_next_activation_has_new_identity(self):
        gate = RecognitionGate()
        gate.update(True)
        self.assertTrue(gate.update(False))
        self.assertFalse(gate.recognition_enabled)
        self.assertFalse(gate.movement_allowed)
        self.assertFalse(gate.update(False))
        self.assertTrue(gate.update(True))
        self.assertEqual(gate.activation_id, 2)

    def test_invalid_event_cannot_activate_recognition(self):
        gate = RecognitionGate()
        for value in ("0", "1", None, 0, 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                gate.update(value)
        self.assertFalse(gate.recognition_enabled)

    @unittest.skipUnless(shutil.which("g++"), "g++ necessário para testar a lógica da ESP32")
    def test_firmware_fixed_window_and_clock_rollover(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = str(Path(directory) / "recognition-window")
            subprocess.run([
                "g++", "-std=c++11", "-Wall", "-Wextra", "-Werror",
                "-I", str(ROOT / "firmware/ControleESP32"),
                str(ROOT / "tests/recognition_window.cpp"), "-o", executable,
            ], check=True, capture_output=True, text=True)
            subprocess.run([executable], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()

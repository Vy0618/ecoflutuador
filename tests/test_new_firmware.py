from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("g++"), "g++ necessário para a simulação")
class NewFirmwareTests(unittest.TestCase):
    def test_protocol_sensors_motors_watchdog_and_fixed_window(self):
        with tempfile.TemporaryDirectory() as folder:
            for core, usb in ((2, 0), (3, 1)):
                binary = str(Path(folder) / f"firmware-{core}-{usb}")
                subprocess.run([
                    "g++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                    f"-DTEST_CORE_VERSION={core}", f"-DECO_SERIAL_USB={usb}",
                    "-I", str(ROOT / "tests/firmware_stubs"),
                    "-I", str(ROOT / "firmware/ControleESP32"),
                    str(ROOT / "tests/new_firmware.cpp"), "-o", binary,
                ], check=True, capture_output=True, text=True)
                for scenario in ("motors", "oled", "oled_failed", "pwm_failed"):
                    with self.subTest(core=core, usb=usb, scenario=scenario):
                        result = subprocess.run([binary, scenario], capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

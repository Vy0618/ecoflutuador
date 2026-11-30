import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ecoflutuador.detection.types import Detection
spec = importlib.util.spec_from_file_location("recognition_video", ROOT / "object-ident.py")
recognition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recognition)


class VideoDisplayTests(unittest.TestCase):
    def test_mode_argument_errors_happen_before_camera_or_serial(self):
        for flags in (("--output", "motors"), ("--ultrasonic",), ("--no-ultrasonic",),
                      ("--serial-port", "test-port", "--output", "invalid"),
                      ("--serial-port", "test-port", "--ultrasonic", "--no-ultrasonic"),
                      ("--duration", "nan"), ("--duration", "inf"), ("--duration", "0")):
            with self.subTest(flags=flags), patch.object(sys, "argv", ["object-ident.py", *flags]), \
                 patch.object(recognition, "create_detector") as detector, \
                 patch.object(recognition, "run_live") as link, patch.object(sys, "stderr"):
                with self.assertRaises(SystemExit) as error:
                    recognition.main()
                self.assertEqual(error.exception.code, 2)
                detector.assert_not_called()
                link.assert_not_called()

    def test_static_image_supports_image_output_and_previous_output_argument(self):
        for flag in ("--image-output", "--output"):
            detector = MagicMock()
            detector.detect.return_value = [Detection("cell phone", .9, (20, 20, 120, 220))]
            with self.subTest(flag=flag), \
                 patch.object(sys, "argv", ["object-ident.py", "--image", "input.jpg", flag, "result.jpg"]), \
                 patch.object(recognition, "create_detector", return_value=detector), \
                 patch.object(recognition, "CommandLog"), \
                 patch.object(recognition.cv2, "imread", return_value=np.zeros((480, 640, 3), dtype=np.uint8)), \
                 patch.object(recognition.cv2, "imwrite", return_value=True) as write, \
                 patch.object(recognition, "run_live") as link, patch("builtins.print") as output:
                self.assertEqual(recognition.main(), 0)
                self.assertEqual(write.call_args.args[0], "result.jpg")
                detector.detect.assert_called_once()
                link.assert_not_called()
                output.assert_called_once_with("Objetos detectados: 1")

    def test_live_delegates_without_loading_model_in_ui_process(self):
        for flags, show in (([], True), (["--display"], True), (["--no-display"], False)):
            gui = {name: MagicMock() for name in (
                "namedWindow", "resizeWindow", "moveWindow", "waitKey", "destroyAllWindows")}
            with self.subTest(flags=flags), \
                 patch.object(sys, "argv", ["object-ident.py", "--detector", "yolo", "--serial-port", "/dev/ttyAMA0", "--output", "motors", *flags]), \
                 patch.object(recognition, "run_live") as live, \
                 patch.object(recognition, "create_detector") as create, \
                 patch.object(recognition, "CommandLog") as log, \
                 patch.dict(recognition.os.environ, {"DISPLAY": ":test"}), \
                 patch.object(recognition.cv2, "getBuildInformation", return_value="GUI: QT5"), \
                 patch.multiple(recognition.cv2, **gui):
                self.assertEqual(recognition.main(), 0)
                config, args = live.call_args.args[:2]
                self.assertEqual(config["detector"], "yolo")
                self.assertEqual(args.serial_port, "/dev/ttyAMA0")
                self.assertEqual(args.output, "motors")
                self.assertEqual(args.display, show)
                create.assert_not_called()
                log.return_value.close.assert_called_once()
            for function in gui.values():
                self.assertEqual(function.called, show)

    def test_live_failure_is_reported_and_log_closed(self):
        with patch.object(sys, "argv", ["object-ident.py", "--no-display"]), \
             patch.object(recognition, "run_live", side_effect=RuntimeError("parada final nao confirmada")), \
             patch.object(recognition, "CommandLog") as log, \
             patch.object(sys, "stderr"):
            self.assertEqual(recognition.main(), 1)
            log.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()

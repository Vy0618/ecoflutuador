"""YOLO opcional: configuracao, coordenadas e navegacao existentes."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import load_config
from ecoflutuador.detection.types import Detection
from ecoflutuador.navigation import Navigation
from models.yolo_ecoflutuador import YoloDetector

spec = importlib.util.spec_from_file_location("recognition_yolo", ROOT / "object-ident.py")
recognition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recognition)


class YoloIntegrationTests(unittest.TestCase):
    def test_legacy_config_and_override_validate_only_selected_model(self):
        profile = json.loads((ROOT / "config.json").read_text())
        profile.pop("detector")
        for key in ("model_path", "config_path", "labels_path"):
            profile["ssd_mobilenet"][key] = str(ROOT / profile["ssd_mobilenet"][key])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps(profile))
            self.assertEqual(load_config(path)["detector"], "ssd_mobilenet")
            profile.pop("ssd_mobilenet")
            Path(folder, "weights.onnx").touch()
            Path(folder, "classes.txt").write_text("bottle\n")
            profile["yolo"].update(model_path="weights.onnx", labels_path="classes.txt")
            path.write_text(json.dumps(profile))
            config = load_config(path, detector="yolo")
            self.assertEqual(config["yolo"]["model_path"], str(Path(folder, "weights.onnx")))
            self.assertEqual(config["yolo"]["labels_path"], str(Path(folder, "classes.txt")))
            for field, value in (("image_size", 0), ("image_size", True),
                                 ("confidence_threshold", float("nan")), ("device", "cuda")):
                broken = json.loads(json.dumps(profile))
                broken["yolo"][field] = value
                path.write_text(json.dumps(broken))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    load_config(path, detector="yolo")

    def test_both_detectors_work_without_ultralytics(self):
        with patch.dict(sys.modules, {"ultralytics": None, "torch": None}), \
             patch("cv2.dnn.readNetFromTensorflow"), \
             patch("cv2.dnn.readNetFromONNX"):
            recognition.create_detector(load_config())
            recognition.create_detector(load_config(detector="yolo"))

    def test_unknown_class_is_reported(self):
        config = load_config(detector="yolo")
        config["yolo"]["detection_types"] = ["cell phone"]
        with patch("cv2.dnn.readNetFromONNX") as read_network, \
             self.assertRaisesRegex(ValueError, "cell phone"):
            recognition.create_detector(config)
        read_network.assert_not_called()

    def test_original_coordinates_filtering_and_real_navigation(self):
        net = MagicMock()
        config = load_config(detector="yolo")
        config["image_processing"].update(max_width=160, max_height=120)
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        with patch("cv2.dnn.readNetFromONNX", return_value=net):
            detector = recognition.create_detector(config)
        nav = Navigation(allowed_classes=config["yolo"]["detection_types"], target_max_distance_px=640)
        # 640x480 -> 320x320: escala 0,5 e padding vertical de 40 pixels.
        for bbox, command in (((60, 60, 100, 140), "d"), ((300, 60, 340, 140), "w"),
                              ((480, 60, 520, 140), "a"), ((480, 370, 520, 410), "s")):
            x1, y1, x2, y2 = bbox
            row = [x1*.5, y1*.5+40, x2*.5, y2*.5+40, .9, 0]
            net.forward.return_value = np.array([[row,
                [*row[:4], .9, 1], [*row[:4], .1, 0],
                [20, 20, 10, 10, .9, 0], [*row[:4], float("nan"), 0],
                [float("inf"), 0, 20, 20, .9, 0]]], dtype=np.float32)
            detections = recognition.detect_frame(detector, frame, config)
            self.assertEqual(len(detections), 1)
            self.assertIsInstance(detections[0], Detection)
            self.assertEqual(detections[0].bbox, bbox)
            self.assertEqual(net.setInput.call_args.args[0].shape, (1, 3, 320, 320))
            self.assertEqual(nav.update(detections, 640, 480).command, command)
        net.forward.return_value = np.zeros((1, 0, 6), dtype=np.float32)
        self.assertEqual(recognition.detect_frame(detector, frame, config), [])
        net.forward.return_value = np.array([[[-20, -10, 700, 500, .9, 0]]], dtype=np.float32)
        self.assertEqual(detector.detect(frame)[0].bbox, (0, 0, 639, 479))

    def test_yolo_cli_static_image_uses_selected_classes(self):
        detector = MagicMock()
        detector.detect.return_value = [Detection("bottle", .9, (10, 10, 80, 100))]
        with patch.object(sys, "argv", ["object-ident.py", "--detector", "yolo", "--image", "in.jpg", "--image-output", "out.jpg"]), \
             patch.object(recognition, "create_detector", return_value=detector) as create, \
             patch.object(recognition, "Navigation", wraps=Navigation) as navigation, \
             patch.object(recognition, "CommandLog"), \
             patch.object(recognition.cv2, "imread", return_value=np.zeros((480, 640, 3), dtype=np.uint8)), \
             patch.object(recognition.cv2, "imwrite", return_value=True), \
             patch.object(recognition, "run_live") as serial:
            self.assertEqual(recognition.main(), 0)
            self.assertEqual(create.call_args.args[0]["detector"], "yolo")
            self.assertEqual(navigation.call_args.kwargs["allowed_classes"], ["bottle"])
            serial.assert_not_called()


if __name__ == "__main__":
    unittest.main()

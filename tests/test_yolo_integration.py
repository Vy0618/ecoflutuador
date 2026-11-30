"""YOLO opcional: configuracao, coordenadas e navegacao existentes."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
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
            Path(folder, "weights.pt").touch()
            profile["yolo"]["model_path"] = "weights.pt"
            path.write_text(json.dumps(profile))
            config = load_config(path, detector="yolo")
            self.assertEqual(config["yolo"]["model_path"], str(Path(folder, "weights.pt")))
            self.assertEqual(config["yolo"]["detection_types"], ["bottle"])
            for field, value in (("image_size", 0), ("image_size", True),
                                 ("confidence_threshold", float("nan")), ("device", "")):
                broken = json.loads(json.dumps(profile))
                broken["yolo"][field] = value
                path.write_text(json.dumps(broken))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    load_config(path, detector="yolo")

    def test_ssd_does_not_import_optional_dependency(self):
        with patch.dict(sys.modules, {"ultralytics": None}), patch("cv2.dnn.readNetFromTensorflow"):
            recognition.create_detector(load_config())
        with patch.dict(sys.modules, {"ultralytics": None}):
            with self.assertRaisesRegex(RuntimeError, "Instale"):
                recognition.create_detector(load_config(detector="yolo"))

    def test_unknown_class_is_reported(self):
        model = MagicMock(names={0: "bottle"})
        with patch.dict(sys.modules, {"ultralytics": SimpleNamespace(YOLO=MagicMock(return_value=model))}):
            config = load_config(detector="yolo")
            config["yolo"]["detection_types"] = ["cell phone"]
            with self.assertRaisesRegex(ValueError, "cell phone"):
                recognition.create_detector(config)

    @staticmethod
    def box(class_id, confidence, bbox):
        return SimpleNamespace(cls=np.array([class_id]), conf=np.array([confidence]), xyxy=np.array([bbox]))

    def test_original_coordinates_filtering_and_real_navigation(self):
        model = MagicMock(names={0: "bottle", 1: "plastic"})
        config = load_config(detector="yolo")
        config["image_processing"].update(max_width=160, max_height=120)
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        with patch.dict(sys.modules, {"ultralytics": SimpleNamespace(YOLO=MagicMock(return_value=model))}):
            detector = recognition.create_detector(config)
        nav = Navigation(allowed_classes=config["yolo"]["detection_types"], target_max_distance_px=640)
        for bbox, command in (((60, 60, 100, 140), "d"), ((300, 60, 340, 140), "w"),
                              ((480, 60, 520, 140), "a"), ((480, 370, 520, 410), "s")):
            model.predict.return_value = [SimpleNamespace(boxes=[
                self.box(0, .9, bbox), self.box(1, .9, bbox), self.box(0, .1, bbox),
                self.box(0, .9, (20, 20, 10, 10)), self.box(0, float("nan"), bbox),
                self.box(0, .9, (float("inf"), 0, 20, 20)),
            ])]
            detections = recognition.detect_frame(detector, frame, config)
            self.assertEqual(len(detections), 1)
            self.assertIsInstance(detections[0], Detection)
            self.assertEqual(detections[0].bbox, bbox)
            self.assertIs(model.predict.call_args.kwargs["source"], frame)
            self.assertEqual(nav.update(detections, 640, 480).command, command)
        model.predict.return_value = [SimpleNamespace(boxes=[])]
        self.assertEqual(recognition.detect_frame(detector, frame, config), [])
        model.predict.return_value = [SimpleNamespace(boxes=[self.box(0, .9, (-20, -10, 700, 500))])]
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

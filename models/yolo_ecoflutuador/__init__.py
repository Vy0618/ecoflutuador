"""Detector independente para integração com o EcoFlutuador."""

from .types import Detection
from .yolo_detector import EXPECTED_CLASSES, YoloDetector

__all__ = ["Detection", "EXPECTED_CLASSES", "YoloDetector"]

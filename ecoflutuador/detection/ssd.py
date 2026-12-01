"""SSD MobileNet V3 COCO, com caixas no espaço do frame original."""
from pathlib import Path
import cv2
import numpy as np
from .types import Detection


class SsdDetector:
    def __init__(self, profile):
        self.labels = Path(profile['labels_path']).read_text(encoding='utf-8').splitlines()
        self.allowed = set(profile['detection_types'])
        unknown = self.allowed.difference(self.labels)
        if unknown:
            raise ValueError(f'Classes ausentes no SSD: {sorted(unknown)}')
        self.threshold = profile['confidence_threshold']
        self.net = cv2.dnn_DetectionModel(profile['model_path'], profile['config_path'])
        self.net.setInputSize(profile['input_width'], profile['input_height'])
        self.net.setInputScale(1 / 127.5)
        self.net.setInputMean((127.5, 127.5, 127.5))
        self.net.setInputSwapRB(True)
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)

    def detect(self, frame):
        ids, confidences, boxes = self.net.detect(frame, confThreshold=self.threshold, nmsThreshold=.2)
        height, width = frame.shape[:2]
        detections = []
        for class_id, confidence, box in zip(np.asarray(ids).reshape(-1),
                                              np.asarray(confidences).reshape(-1), boxes):
            index = int(class_id) - 1
            if not 0 <= index < len(self.labels):
                continue
            name = self.labels[index]
            if name not in self.allowed or not np.isfinite(confidence) or confidence < self.threshold:
                continue
            if not np.isfinite(box).all():
                continue
            x, y, w, h = map(int, box)
            x1, y1 = max(0, x), max(0, y)
            x2, y2 = min(width - 1, x + w), min(height - 1, y + h)
            if x2 > x1 and y2 > y1:
                detections.append(Detection(name, float(confidence), (x1, y1, x2, y2)))
        return detections

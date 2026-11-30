"""Detector YOLO ONNX executado pelo OpenCV em CPU."""

from pathlib import Path

import cv2
import numpy as np

from .types import Detection


EXPECTED_CLASSES = ("bottle", "can", "carton", "paper", "plastic")


class YoloDetector:
    def __init__(
        self,
        model_path: str | Path = Path(__file__).resolve().parent / "models" / "best (1).onnx",
        labels_path: str | Path = Path(__file__).resolve().parent / "models" / "classes.txt",
        confidence_threshold: float = 0.45,
        image_size: int = 320,
        device: str = "cpu",
        allowed_classes=EXPECTED_CLASSES,
    ) -> None:
        if device != "cpu":
            raise ValueError("O detector YOLO ONNX usa apenas device='cpu'")
        model_file = Path(model_path)
        labels_file = Path(labels_path)
        if not model_file.is_file():
            raise FileNotFoundError(f"Modelo YOLO ONNX não encontrado: {model_file.resolve()}")
        if not labels_file.is_file():
            raise FileNotFoundError(f"Rótulos YOLO não encontrados: {labels_file.resolve()}")
        self.class_names = [line.strip() for line in labels_file.read_text(encoding="utf-8").splitlines()
                            if line.strip()]
        self.allowed_classes = set(allowed_classes)
        unknown = self.allowed_classes.difference(self.class_names)
        if unknown:
            raise ValueError(f"Classes ausentes no modelo YOLO: {', '.join(sorted(unknown))}")
        self.confidence_threshold = confidence_threshold
        self.image_size = image_size
        self.device = device
        self.net = cv2.dnn.readNetFromONNX(str(model_file))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)

    def detect(self, frame: np.ndarray) -> list[Detection]:
        """Retorna caixas no espaço da imagem BGR original."""
        height, width = frame.shape[:2]
        scale = min(self.image_size / width, self.image_size / height)
        resized_width = round(width * scale)
        resized_height = round(height * scale)
        resized = cv2.resize(frame, (resized_width, resized_height), interpolation=cv2.INTER_LINEAR)
        pad_x = (self.image_size - resized_width) // 2
        pad_y = (self.image_size - resized_height) // 2
        image = np.full((self.image_size, self.image_size, 3), 114, dtype=np.uint8)
        image[pad_y:pad_y + resized_height, pad_x:pad_x + resized_width] = resized
        blob = cv2.dnn.blobFromImage(image, scalefactor=1 / 255, swapRB=True, crop=False)
        self.net.setInput(blob)
        output = self.net.forward()
        if output.ndim != 3 or output.shape[0] != 1 or output.shape[2] != 6:
            raise ValueError(f"Saída YOLO ONNX inesperada: {output.shape}")
        detections = []
        for x1, y1, x2, y2, confidence, class_id in output[0]:
            values = (x1, y1, x2, y2, confidence, class_id)
            if not np.isfinite(values).all() or confidence < self.confidence_threshold:
                continue
            index = int(class_id)
            if index < 0 or index >= len(self.class_names) or class_id != index:
                continue
            class_name = self.class_names[index]
            if class_name not in self.allowed_classes:
                continue
            x1 = max(0, min(width - 1, int((x1 - pad_x) / scale)))
            y1 = max(0, min(height - 1, int((y1 - pad_y) / scale)))
            x2 = max(0, min(width - 1, int((x2 - pad_x) / scale)))
            y2 = max(0, min(height - 1, int((y2 - pad_y) / scale)))
            if x2 > x1 and y2 > y1:
                detections.append(Detection(class_name, float(confidence), (x1, y1, x2, y2)))
        return detections

"""Criacao e pre-processamento dos detectores intercambiaveis."""
from .ssd_mobilenet_detector import SsdMobileNetDetector
from ecoflutuador.image_processing import prepare_frame, restore_coordinates


def create_detector(config):
    backend = config.get("detector", "ssd_mobilenet")
    model = config[backend]
    if backend == "yolo":
        from models.yolo_ecoflutuador import YoloDetector
        return YoloDetector(
            model_path=model["model_path"], labels_path=model["labels_path"],
            confidence_threshold=model["confidence_threshold"],
            image_size=model["image_size"], device=model.get("device", "cpu"),
            allowed_classes=model["detection_types"],
        )
    return SsdMobileNetDetector(
        model_path=model["model_path"], config_path=model["config_path"],
        labels_path=model["labels_path"], confidence_threshold=model["confidence_threshold"],
        input_width=model["input_width"], input_height=model["input_height"],
        allowed_classes=model["detection_types"],
    )


def detect_frame(detector, frame, config):
    if config.get("detector", "ssd_mobilenet") == "yolo":
        return detector.detect(frame)
    processed = prepare_frame(frame, config["image_processing"])
    return restore_coordinates(detector.detect(processed), processed.shape, frame.shape)



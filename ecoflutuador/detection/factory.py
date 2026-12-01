"""A fábrica recebe o JSON já carregado; não lê configurações adicionais."""


def create_detector(config):
    name = config['detector']
    profile = config[name]
    if name == 'ssd_mobilenet':
        from .ssd import SsdDetector
        return SsdDetector(profile)
    if name == 'yolo':
        from models.yolo_ecoflutuador.yolo_detector import YoloDetector
        return YoloDetector(model_path=profile['model_path'], labels_path=profile['labels_path'],
                            confidence_threshold=profile['confidence_threshold'],
                            image_size=profile['image_size'], device=profile['device'],
                            allowed_classes=profile['detection_types'])
    raise ValueError(f'Detector desconhecido: {name}')

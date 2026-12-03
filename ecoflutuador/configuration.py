"""Uma leitura de JSON; caminhos relativos ao próprio arquivo de configuração."""
import json
import math
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config.json"
DETECTORS = ("ssd_mobilenet", "yolo")


def load_config(path=None, *, detector=None, serial_port=None, output=None,
                camera_index=None, display=None):
    source = Path(path).expanduser().resolve() if path is not None else DEFAULT_CONFIG
    with source.open(encoding="utf-8") as stream:
        config = json.load(stream)
    if not isinstance(config, dict):
        raise ValueError("A raiz do config.json deve ser um objeto")
    try:
        if detector is not None:
            config["detector"] = detector
        for section, key, value in (("serial", "port", serial_port), ("serial", "output", output),
                                    ("camera", "device_index", camera_index), ("display", "enabled", display)):
            if value is not None:
                config[section][key] = value
        selected = config["detector"]
        if selected not in DETECTORS:
            raise ValueError(f"Detector inválido: {selected}")
        if config["serial"]["output"] not in ("motors", "oled", "none"):
            raise ValueError("serial.output deve ser motors, oled ou none")
        if not isinstance(config["serial"]["port"], str) or not config["serial"]["port"].strip():
            raise ValueError("serial.port deve indicar uma porta")
        if type(config["display"]["enabled"]) is not bool:
            raise ValueError("display.enabled deve ser booleano")
        for key in ("device_index", "width", "height", "fps"):
            value = config["camera"][key]
            if type(value) is not int or value < (0 if key == "device_index" else 1):
                raise ValueError(f"camera.{key} inválido")
        for section, key, maximum in (("runtime", "control_interval_s", .1),
                                      ("runtime", "command_interval_s", 1),
                                      ("display", "bottom_zone_ratio", 1),
                                      ("navigation", "target_hold_ms", 3000),
                                      ("navigation", "max_result_age_ms", 3000),
                                      ("navigation", "target_reacquire_ms", 30000),
                                      (selected, "confidence_threshold", 1)):
            value = config[section][key]
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
                raise ValueError(f"{section}.{key} deve estar entre 0 (exclusivo) e {maximum}")
        interval = config["detection_interval_ms"]
        if type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0:
            raise ValueError("detection_interval_ms deve ser positivo")
        if selected == "yolo" and config[selected]["device"] != "cpu":
            raise ValueError("Este projeto usa YOLO em CPU")
        profile = config[selected]
        sizes = ("input_width", "input_height") if selected == "ssd_mobilenet" else ("image_size",)
        for key in sizes:
            if type(profile[key]) is not int or profile[key] <= 0:
                raise ValueError(f"{selected}.{key} deve ser inteiro positivo")
        classes = profile["detection_types"]
        if not isinstance(classes, list) or not classes or any(not isinstance(c, str) or not c for c in classes):
            raise ValueError(f"{selected}.detection_types deve ser uma lista de classes")
        navigation = config['navigation']
        for key, maximum in (('target_max_distance_px', 10000), ('horizontal_hysteresis_ratio', .15)):
            value = navigation[key]
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
                raise ValueError(f'navigation.{key} inválido')
        for key, minimum, maximum in (('target_distance_growth_px_s', 0, 10000),
                                      ('target_distance_cap_px', navigation['target_max_distance_px'], 10000),
                                      ('target_max_size_ratio', 1.01, 10),
                                      ('target_approach_size_ratio', navigation['target_max_size_ratio'], 10),
                                      ('target_approach_growth_ms', 1, 3000),
                                      ('target_ambiguity_margin', 0, 1),
                                      ('horizontal_smoothing_ms', 0, 500),
                                      ('horizontal_max_lag_ratio', 0, .15)):
            value = navigation[key]
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not minimum <= value <= maximum):
                raise ValueError(f'navigation.{key} deve estar entre {minimum} e {maximum}')
        # Normaliza ambos os perfis; exige arquivos apenas do selecionado.
        for name in DETECTORS:
            for key in ("model_path", "config_path", "labels_path"):
                if key not in config.get(name, {}):
                    if name == selected and (key != "config_path" or name == "ssd_mobilenet"):
                        raise ValueError(f"Falta {name}.{key}")
                    continue
                file = (source.parent / Path(config[name][key]).expanduser()).resolve()
                config[name][key] = str(file)
                if name == selected and not file.is_file():
                    raise FileNotFoundError(f"Arquivo do modelo não encontrado: {file}")
    except (KeyError, TypeError) as error:
        raise ValueError(f"Configuração incompleta ou inválida: {error}") from error
    config["config_file"] = str(source)
    return config

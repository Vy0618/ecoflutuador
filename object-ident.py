#!/usr/bin/env python3
"""Reconhecimento de objetos e navegacao do EcoFlutuador com SSD MobileNet V3 ou YOLO."""
import argparse
import math
import os
from pathlib import Path
import sys

import cv2

from config import CONFIG_FILE, load_config
from ecoflutuador.detection.factory import create_detector, detect_frame
from ecoflutuador.runtime import run_live
from ecoflutuador.regions import regions_for_frame
from ecoflutuador.command_log import CommandLog
from ecoflutuador.navigation import COMMANDS, Navigation, record_navigation


WINDOW = "EcoFlutuador - Reconhecimento"


def annotate(frame, detections, bottom_zone_ratio=0.8, navigation=None):
    image = frame.copy()
    height, width = image.shape[:2]
    regions = regions_for_frame(width, height, bottom_zone_ratio)
    line_y = regions.line_y
    first_x, second_x = regions.first_x, regions.second_x
    color = (0, 230, 255)
    cv2.line(image, (0, line_y), (width - 1, line_y), color, 2)
    for x in (first_x, second_x):
        cv2.line(image, (x, 0), (x, line_y), color, 2)
    scale = .6 * min(1, width / 640)
    for label, center_x, text_y in (
        (f"ESQUERDA [{COMMANDS['esquerda']}]", first_x // 2, 25),
        (f"MEIO [{COMMANDS['meio']}]", (first_x + second_x) // 2, 25),
        (f"DIREITA [{COMMANDS['direita']}]", (second_x + width) // 2, 25),
        (f"BAIXO [{COMMANDS['baixo']}]", width // 2, line_y + (height - line_y) // 2),
    ):
        text_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0]
        position = (max(0, center_x - text_width // 2), min(height - 4, text_y))
        cv2.putText(image, label, position, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(image, label, position, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)
    for detection in detections:
        x1, y1, x2, y2 = detection.bbox
        selected = navigation is not None and navigation.selected is detection
        cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 0), 3 if selected else 1)
        label = f"{detection.class_name.upper()} {detection.confidence:.0%}"
        if selected:
            label += " ALVO"
            cv2.circle(image, detection.centroid, 5, (0, 255, 0), -1)
        label_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0]
        position = (max(0, min(x1, width - label_width - 4)), max(45, y1 - 8))
        cv2.putText(image, label, position, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(image, label, position, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 255, 0), 1, cv2.LINE_AA)
    if navigation is not None:
        status = f"COMANDO: {navigation.command} | REGIAO: {(navigation.region or 'sem alvo').upper()}"
        position = (8, height - 10)
        for ink, thickness in (((0, 0, 0), 3), (color, 1)):
            cv2.putText(image, status, position, cv2.FONT_HERSHEY_SIMPLEX, scale, ink, thickness, cv2.LINE_AA)
        if navigation.approach_complete:
            cv2.putText(image, "OBJETIVO DETECTADO", (8, height - 32),
                        cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-c", "--config", type=Path, default=CONFIG_FILE)
    parser.add_argument("--camera-index", type=int)
    parser.add_argument("--detector", choices=("ssd_mobilenet", "yolo"),
                        help="Modelo de deteccao; substitui a escolha do config.json")
    parser.add_argument("--serial-port", help="UART da Raspberry para o ESP32, por exemplo /dev/ttyAMA0")
    parser.add_argument("--output", help="Saida ESP32: oled (padrao) ou motors; com --image, aceita o caminho de saida antigo")
    sensor = parser.add_mutually_exclusive_group()
    sensor.add_argument("--ultrasonic", dest="ultrasonic", action="store_true", default=None,
                        help="Exige proximidade em qualquer um dos tres HC-SR04 (padrao com motors)")
    sensor.add_argument("--no-ultrasonic", dest="ultrasonic", action="store_false",
                        help="Opera continuamente, sem exigir disparo do sensor (padrao com oled)")
    parser.add_argument("--duration", type=float, help="Encerra apos N segundos")
    parser.add_argument("--image", type=Path, help="Reconhece imagem sem abrir webcam")
    parser.add_argument("--image-output", type=Path, help="Caminho da imagem anotada; exige --image")
    parser.add_argument("--log-file", type=Path, default=Path(__file__).resolve().parent / "logs" / "recognition.jsonl",
                        help="Arquivo de registros; cada registro tambem aparece no terminal")
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--display", dest="display", action="store_true",
                         help="Exibe o video com as linhas (padrao)")
    display.add_argument("--no-display", dest="display", action="store_false",
                         help="Executa sem janela, somente quando solicitado")
    parser.set_defaults(display=True)
    args = parser.parse_args()
    image_output = args.image_output
    if args.image:
        if args.output and image_output:
            parser.error("Com --image, escolha --image-output ou o antigo --output")
        image_output = image_output or (Path(args.output) if args.output else None)
        if image_output is None:
            parser.error("Use --image com --image-output (ou --output)")
    else:
        if image_output is not None:
            parser.error("--image-output exige --image")
        if args.output not in (None, "oled", "motors"):
            parser.error("--output deve ser oled ou motors")
    if args.image and args.serial_port:
        parser.error("--serial-port exige reconhecimento pela webcam")
    if not args.serial_port and (args.ultrasonic is not None or (args.output and not args.image)):
        parser.error("Os argumentos de modo exigem --serial-port")
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error("--duration deve ser positivo e finito")
    if args.camera_index is not None and args.camera_index < 0:
        parser.error("--camera-index deve ser nao negativo")
    window_created = False
    log = None
    navigation = None
    exit_code = 0
    mode = "serial" if args.serial_port else "terminal"
    try:
        config = load_config(args.config, detector=args.detector) if args.detector else load_config(args.config)
        if args.camera_index is not None:
            config["camera"]["device_index"] = args.camera_index
        bottom_zone_ratio = config["display"]["bottom_zone_ratio"]
        navigation_settings = {**config["navigation"], "bottom_zone_ratio": bottom_zone_ratio,
                               "allowed_classes": config[config["detector"]]["detection_types"]}
        navigation_settings.pop("target_hold_ms", None)
        navigation = Navigation(**navigation_settings)
        log = CommandLog(args.log_file)
        log.record(evento="configuracao", arquivo=str(args.config.resolve()),
                   detector=config["detector"], parametros=config)
        if args.image:
            detector = create_detector(config)
            frame = cv2.imread(str(args.image))
            if frame is None:
                raise ValueError(f"Nao foi possivel ler {args.image}")
            detections = detect_frame(detector, frame, config)
            result = navigation.update(detections, frame.shape[1], frame.shape[0])
            record_navigation(log, result, detections)
            if not cv2.imwrite(str(image_output), annotate(frame, detections, bottom_zone_ratio, result)):
                raise OSError(f"Nao foi possivel salvar {image_output}")
            print(f"Objetos detectados: {len(detections)}")
            return 0
        show = args.display
        if show:
            gui = next((line for line in cv2.getBuildInformation().splitlines()
                        if line.strip().startswith("GUI:")), "GUI: NONE")
            if gui.split(":", 1)[1].strip() == "NONE":
                raise RuntimeError("Instale opencv-python com GUI usando requirements.txt")
            if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                raise RuntimeError("Abra em um terminal da sessao grafica, ou use --no-display")
            cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
            window_created = True
            cv2.resizeWindow(WINDOW, config["camera"]["width"], config["camera"]["height"])
            cv2.moveWindow(WINDOW, 40, 40)
            cv2.waitKey(1)
        run_live(config, args, log, annotate, WINDOW)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        exit_code = 1
        if log:
            log.record(evento="erro", mensagem=str(exc), comando="s", modo=mode)
        print(f"Falha no reconhecimento: {exc}", file=sys.stderr)
    finally:
        try:
            if log:
                try:
                    if navigation:
                        record_navigation(log, navigation.stop(), [], event="encerramento", mode=mode)
                finally:
                    log.close()
        finally:
            if window_created:
                cv2.destroyAllWindows()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

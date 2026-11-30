"""Video responsivo, supervisao da inferencia e controle independente da UART."""
import time
import cv2

from .camera import LatestFrameCamera, WebcamConfig
from .control import AutonomousControl
from .inference import InferenceWorker


def run_live(config, args, log, annotate, window):
    settings = config["runtime"]
    control = AutonomousControl(config, log, args.serial_port, args.output or "oled", args.ultrasonic)
    worker = InferenceWorker(config, log)
    camera = None
    last_frame = None
    visual_result = None
    camera_settings = WebcamConfig(**config["camera"])
    start = time.monotonic()
    next_camera = start
    retry_delay = settings["retry_initial_s"]
    last_display = 0.0
    camera_generation = 0
    recognition_epoch = None
    control.start()
    try:
        while args.duration is None or time.monotonic() - start < args.duration:
            now = time.monotonic()
            recognition_enabled, current_epoch, valid_after = control.recognition_state()
            if current_epoch != recognition_epoch:
                visual_result = None
                recognition_epoch = current_epoch
            if camera is None and now >= next_camera:
                try:
                    camera = LatestFrameCamera(camera_settings.open_camera(), target_fps=camera_settings.fps)
                    camera_started = now
                    camera_generation += 1
                    log.record(evento="camera_conectada", detector=config["detector"],
                               fps_configurado=camera_settings.fps, video_habilitado=args.display)
                except Exception as error:
                    log.record(evento="camera_falha", mensagem=str(error), nova_tentativa_s=retry_delay)
                    next_camera = time.monotonic() + retry_delay
                    retry_delay = min(settings["retry_max_s"], retry_delay * 2)
            packet = None
            if camera:
                try:
                    packet = camera.latest()
                    last_capture = camera_started if packet is None else packet[1]
                    if now - last_capture >= settings["camera_timeout_s"]:
                        raise TimeoutError("Camera sem frame recente")
                    if packet:
                        retry_delay = settings["retry_initial_s"]
                        last_frame = packet[2]
                        # Identidade unica mesmo quando uma nova camera reinicia sua sequencia.
                        packet = ((camera_generation, packet[0]), packet[1], packet[2])
                except Exception as error:
                    log.record(evento="camera_falha", mensagem=str(error), nova_tentativa_s=retry_delay)
                    camera.close()
                    camera = None
                    next_camera = time.monotonic() + retry_delay
                    retry_delay = min(settings["retry_max_s"], retry_delay * 2)
            result = worker.poll() if recognition_enabled else None
            if result and result.captured_at >= valid_after and now - result.captured_at < settings["result_max_age_s"]:
                visual_result = result
                log.record(evento="inferencia_concluida", sequencia=result.sequence,
                           inferencia_ms=result.inference_ms,
                           idade_ms=(time.monotonic() - result.captured_at) * 1000,
                           objetos=len(result.detections))
                control.publish(result)
            if recognition_enabled and packet and packet[1] >= valid_after and now - packet[1] < settings["result_max_age_s"]:
                worker.submit(packet)
            # Atualiza GUI mesmo sem resultado novo ou durante a reconexao serial.
            if args.display:
                if last_frame is not None and now - last_display >= 1 / camera_settings.fps:
                    state, navigation, detections = control.snapshot()
                    # A visao continua visivel mesmo com a saida de motores indisponivel.
                    if (recognition_enabled and visual_result is not None and
                            now - visual_result.captured_at < settings["result_max_age_s"] and
                            last_frame.shape[:2] == (visual_result.height, visual_result.width)):
                        detections = visual_result.detections
                    image = annotate(last_frame, detections, config["display"]["bottom_zone_ratio"], navigation)
                    cv2.putText(image, f"ESTADO: {state}", (8, 55), cv2.FONT_HERSHEY_SIMPLEX,
                                .45, (0, 230, 255), 1, cv2.LINE_AA)
                    cv2.imshow(window, image)
                    last_display = now
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
                if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                    break
            time.sleep(.01)
    finally:
        # Primeiro interrompe o controle; nunca renova movimentos durante o encerramento.
        try:
            control.close()
        finally:
            try:
                worker.close()
            finally:
                if camera:
                    camera.close()

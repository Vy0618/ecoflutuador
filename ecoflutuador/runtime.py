"""Video e inferencia durante a janela autorizada pela ESP32."""
import time
import cv2

from .camera import LatestFrameCamera, WebcamConfig
from .control import AutonomousControl
from .inference import InferenceWorker


def run_live(config, args, log, annotate, window):
    camera_settings = WebcamConfig(**config["camera"])
    control = AutonomousControl(config, log, args.serial_port, args.output or "oled", args.ultrasonic)
    worker = InferenceWorker(config, log)
    camera = None
    start = time.monotonic()
    last_display = 0.0
    try:
        camera = LatestFrameCamera(camera_settings.open_camera(), target_fps=camera_settings.fps)
        control.start()
        while args.duration is None or time.monotonic() - start < args.duration:
            enabled, _, valid_after = control.recognition_state()
            packet = camera.latest()
            if enabled:
                result = worker.poll()
                if result is not None and result.captured_at >= valid_after:
                    control.publish(result)
                if packet is not None and packet[1] >= valid_after:
                    worker.submit(packet)
            now = time.monotonic()
            if args.display:
                if packet is not None and now - last_display >= 1 / camera_settings.fps:
                    state, navigation, detections = control.snapshot()
                    image = annotate(packet[2], detections, config["display"]["bottom_zone_ratio"], navigation)
                    cv2.putText(image, f"ESTADO: {state}", (8, 55), cv2.FONT_HERSHEY_SIMPLEX,
                                .45, (0, 230, 255), 1, cv2.LINE_AA)
                    cv2.imshow(window, image)
                    last_display = now
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
                if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                    break
            if control.shutdown_error:
                break
            time.sleep(.01)
    finally:
        try:
            control.close()
        finally:
            worker.close()
            if camera:
                camera.close()

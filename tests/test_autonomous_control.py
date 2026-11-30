from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import load_config
from ecoflutuador.control import AutonomousControl
from ecoflutuador.detection.types import Detection
from ecoflutuador.inference import InferenceResult
from test_esp32_link import FakeSerial


def packet(captured, x=80, y=100, detections=None):
    if detections is None:
        detections = [Detection("bottle", .9, (x - 10, y - 10, x + 10, y + 10))]
    return InferenceResult(int(captured * 1000), captured, captured + .1, 640, 480, detections, 100)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        self.time_patch = patch("time.monotonic", side_effect=lambda: self.now)
        self.time_patch.start()
        self.addCleanup(self.time_patch.stop)
        self.log = Mock()
        self.config = load_config()
        self.device = FakeSerial()
        self.serial_patch = patch("serial.Serial", return_value=self.device)
        self.serial = self.serial_patch.start()
        self.addCleanup(self.serial_patch.stop)
        self.control = AutonomousControl(self.config, self.log, "test", clock=lambda: self.now)
        self.control.step()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if self.control.link:
            self.control.link.close()

    def deliver(self, captured=None, **kwargs):
        self.now += .15
        self.control.publish(packet(self.now if captured is None else captured, **kwargs))
        self.control.step()

    def test_navigation_and_serial_all_directions_and_latched_bottom(self):
        self.control.navigation.target_max_distance_px = 640
        for x, y, command in ((80, 100, "d"), (320, 100, "w"), (550, 100, "a"),
                              (550, 390, "s"), (550, 360, "s")):
            self.deliver(x=x, y=y)
            self.assertEqual(self.device.command, command)
        self.assertEqual(self.control.snapshot()[0], "aproximacao_encerrada")
        self.assertTrue(self.control.snapshot()[1].approach_complete)

    def test_frozen_inference_expires_without_extending_movement_by_heartbeat(self):
        self.deliver()
        deadline = self.control.valid_until
        self.now += 1.01
        self.control.step()
        self.assertEqual(self.device.messages[-1], b"h\n")
        self.now = deadline + .001
        self.control.step()
        self.assertEqual(self.device.messages[-1], b"s\n")
        self.assertEqual(self.device.command, "s")
        self.assertEqual(self.control.snapshot()[0], "aguardando_deteccao_recente")
        self.deliver()
        self.assertEqual(self.device.command, "d")

    def test_stale_result_and_out_of_order_result_never_authorize_movement(self):
        self.now = 10
        self.deliver(captured=7)
        self.assertEqual(self.device.command, "s")
        self.deliver()
        accepted = self.control.last_capture
        self.deliver(captured=accepted - .1, x=550)
        self.assertEqual(self.control.last_capture, accepted)
        self.assertEqual(self.device.command, "d")

    def test_missing_target_stops_at_hold_deadline_between_results(self):
        self.deliver()
        self.deliver(detections=[])
        deadline = self.control.navigation.loss_started_at + self.control.navigation.target_hold_ms / 1000
        self.now = deadline + .001
        self.control.step()
        self.assertEqual(self.device.command, "s")

    def test_configured_permanence_holds_and_reacquires_target_on_motors(self):
        self.control.link.close()
        self.config["navigation"]["target_hold_ms"] = 400
        self.device = FakeSerial()
        self.serial.return_value = self.device
        self.control = AutonomousControl(self.config, self.log, "test", clock=lambda: self.now)
        self.control.step()
        self.deliver()
        self.assertEqual(self.device.command, "d")
        self.deliver(detections=[])
        self.assertEqual(self.device.command, "d")
        self.assertEqual(self.control.snapshot()[0], "alvo_temporariamente_perdido")
        self.assertEqual(self.control.navigation.target_hold_ms, 400)
        self.deliver(x=85)
        self.assertEqual(self.device.command, "d")
        self.assertEqual(self.control.navigation.missing_frames, 0)
        self.deliver(detections=[])
        deadline = self.control.navigation.loss_started_at + .4
        self.now = deadline + .001
        self.control.step()
        self.assertEqual(self.device.command, "s")

    def test_one_second_detection_gap_keeps_motors_and_target(self):
        self.deliver()
        self.deliver(detections=[])
        self.now += 1.05
        self.control.step()
        self.assertEqual(self.device.command, "d")
        self.deliver(x=85)
        self.assertEqual(self.device.command, "d")
        self.assertEqual(self.control.navigation.missing_frames, 0)

    def test_sensor_activation_changes_recognition_epoch_once(self):
        self.control.link.close()
        self.device = FakeSerial(iniciar=False)
        self.serial.return_value = self.device
        self.control = AutonomousControl(self.config, self.log, "test", clock=lambda: self.now)
        self.control.step()
        enabled, epoch, _ = self.control.recognition_state()
        self.assertFalse(enabled)
        self.device.iniciar = True
        self.device.replies.append(b"INICIAR:1\n")
        self.control.step()
        self.assertTrue(self.control.recognition_state()[0])
        self.assertEqual(self.control.recognition_state()[1], epoch + 1)
        self.device.replies.append(b"INICIAR:1\n")
        self.control.step()
        self.assertEqual(self.control.recognition_state()[1], epoch + 1)
        self.device.iniciar = False
        self.device.replies.append(b"INICIAR:0\n")
        self.control.step()
        self.assertFalse(self.control.recognition_state()[0])
        self.assertEqual(self.control.recognition_state()[1], epoch + 2)

    def test_timeout_reconnects_automatically_but_requires_post_connection_capture(self):
        self.deliver()
        old_capture = self.now
        self.device.replies.append(b"TIMEOUT:s\n")
        self.control.step()
        self.assertIsNone(self.control.link)
        self.assertTrue(self.device.closed)
        self.assertEqual(self.device.command, "s")
        self.assertEqual(self.control.snapshot()[0], "reconectando")
        next_device = FakeSerial()
        self.serial.return_value = next_device
        self.control.publish(packet(old_capture))
        self.now = self.control.next_connect + .01
        self.control.step()
        self.assertEqual(next_device.command, "s")
        self.deliver(captured=old_capture)
        self.assertEqual(next_device.command, "s")
        self.deliver()
        self.assertEqual(next_device.command, "d")

    def test_sensor_expiry_and_reactivation_discards_crossing_inference(self):
        self.deliver(y=390)
        old_capture = self.now
        self.now += .1
        self.device.replies.extend((b"INICIAR:0\n", b"INICIAR:1\n"))
        self.control.publish(packet(old_capture))
        self.control.step()
        self.assertEqual(self.device.command, "s")
        self.assertFalse(self.control.snapshot()[1].approach_complete)
        self.deliver()
        self.assertEqual(self.device.command, "d")

    def test_sensor_standby_keeps_controller_alive_and_does_not_move(self):
        self.deliver()
        self.device.iniciar = False
        self.device.replies.append(b"INICIAR:0\n")
        self.control.step()
        self.deliver()
        self.assertEqual(self.control.snapshot()[0], "aguardando_sensor")
        self.assertEqual(self.device.command, "s")
        self.device.iniciar = True
        self.device.replies.append(b"INICIAR:1\n")
        self.control.step()
        self.assertEqual(self.device.command, "s")
        self.deliver()
        self.assertEqual(self.device.command, "d")

    def test_repeated_connection_failures_back_off_to_configured_limit(self):
        self.control._disconnect(OSError("desconectado"))
        self.serial.side_effect = OSError("porta ausente")
        delays = []
        for _ in range(8):
            self.now = self.control.next_connect + .01
            self.control.step()
            delays.append(round(self.control.next_connect - self.now))
        self.assertEqual(delays, [2, 4, 8, 16, 30, 30, 30, 30])
        self.assertEqual(self.control.result.command, "s")

    def test_expiry_during_ack_is_followed_by_stop(self):
        original_read = self.device.readline
        def delayed_read(size=-1):
            reply = original_read(size)
            if reply == b"CMD_OK:d\n":
                self.now += 3
            return reply
        self.device.readline = delayed_read
        self.deliver()
        self.assertEqual(self.device.command, "s")
        self.assertEqual(self.control.snapshot()[0], "aguardando_deteccao_recente")

    def test_reset_and_invalid_command_are_recoverable_and_clear_pending_movement(self):
        for reply in (b"CONFIG_REQUIRED\n", b"ERROR:COMANDO_INVALIDO\n"):
            self.deliver()
            self.device.replies.append(reply)
            self.control.publish(packet(self.now))
            self.control.step()
            self.assertIsNone(self.control.link)
            self.assertEqual(self.device.command, "s")
            self.assertEqual(self.control.snapshot()[0], "reconectando")
            self.device = FakeSerial()
            self.serial.return_value = self.device
            self.now = self.control.next_connect + .01
            self.control.step()
            self.assertEqual(self.device.command, "s")

    def test_trace_records_tx_rx_and_ack_latency(self):
        self.deliver()
        events = [call.kwargs for call in self.log.record.call_args_list]
        self.assertTrue(any(e.get("evento") == "serial_tx" and e["mensagem"] == "d" for e in events))
        self.assertTrue(any(e.get("evento") == "serial_rx" and e["mensagem"] == "CMD_OK:d" for e in events))
        self.assertTrue(any(e.get("evento") == "serial_confirmacao" and "espera_ms" in e for e in events))


class ControlThreadTests(unittest.TestCase):
    def test_uart_has_single_owner_and_expires_while_ui_is_idle(self):
        device = FakeSerial()
        owners = []
        original_write = device.write
        def write(message):
            owners.append(threading.current_thread().name)
            return original_write(message)
        device.write = write
        config = load_config()
        config["runtime"].update(result_max_age_s=.15, control_interval_s=.01)
        control = AutonomousControl(config, Mock(), "test")
        def wait_for(predicate):
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if predicate():
                    return
                time.sleep(.005)
            self.fail("Estado esperado nao chegou")
        with patch("serial.Serial", return_value=device):
            control.start()
            try:
                wait_for(lambda: control.snapshot()[0] == "aguardando_deteccao_recente")
                control.publish(packet(time.monotonic()))
                wait_for(lambda: device.command == "d")
                # Nenhuma chamada da GUI ou nova inferencia e necessaria para parar.
                wait_for(lambda: device.command == "s")
            finally:
                control.close()
        self.assertEqual(set(owners), {"controle-uart"})
        self.assertTrue(device.closed)

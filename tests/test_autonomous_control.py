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


def packet(now, x=80, y=100, detections=None):
    if detections is None:
        detections = [Detection('bottle', .9, (x-10, y-10, x+10, y+10))]
    return InferenceResult(int(now*10000), now-.01, now, 640, 480, detections, 10)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        clock = patch('time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.device = FakeSerial(iniciar=False)
        serial = patch('serial.Serial', return_value=self.device)
        self.serial = serial.start()
        self.addCleanup(serial.stop)
        self.log = Mock()
        self.control = AutonomousControl(load_config(), self.log, 'test', clock=lambda: self.now)
        self.control.step()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if self.control.link:
            self.control.link.close()

    def activate(self):
        self.device.iniciar = True
        self.device.replies.append(b'INICIAR:1\n')
        self.control.step()

    def deliver(self, **kwargs):
        self.now += .05
        self.control.publish(packet(self.now, **kwargs))
        self.control.step()

    def test_waiting_sensor_has_no_movement(self):
        self.deliver()
        self.assertEqual(self.device.command, 's')
        self.assertEqual(self.control.snapshot()[0], 'aguardando_sensor')
        self.assertFalse(self.control.recognition_state()[0])

    def test_missing_command_ack_does_not_end_recognition(self):
        self.activate()
        self.device.acknowledge = False
        original_read = self.device.readline

        def read(size=-1):
            self.now += .02
            return original_read(size)

        self.device.readline = read
        self.deliver()
        self.assertEqual(self.device.command, 's')
        self.assertIsNone(self.control.shutdown_error)
        self.assertFalse(self.control.stopped.is_set())
        self.assertTrue(self.control.recognition_state()[0])
        self.device.acknowledge = True
        self.now += .15
        self.deliver()
        self.assertEqual(self.device.command, 'd')

    def test_empty_window_keeps_recognition_and_program_alive(self):
        self.activate()
        for _ in range(100):
            self.deliver(detections=[])
        self.assertEqual(self.device.command, 's')
        self.assertTrue(self.control.recognition_state()[0])
        self.assertEqual(self.control.snapshot()[0], 'reconhecimento_ativo')
        self.assertFalse(self.control.stopped.is_set())
        self.serial.assert_called_once()

    def test_loss_holds_200ms_then_only_stops_motors(self):
        self.activate()
        self.deliver()
        detected_at = self.now
        self.deliver(detections=[])
        self.now = detected_at + .199
        self.control.step()
        self.assertEqual(self.device.command, 'd')
        self.now = detected_at + .201
        self.control.step()
        self.assertEqual(self.device.command, 's')
        self.assertTrue(self.control.recognition_state()[0])
        self.assertFalse(self.control.stopped.is_set())
        self.assertNotIn(b'r\n', self.device.messages)
        self.deliver(x=85)
        self.assertEqual(self.device.command, 'd')

    def test_new_detection_renews_but_repeated_frame_does_not(self):
        self.activate()
        self.deliver()
        old = packet(self.now)
        self.now += .15
        self.control.publish(old)
        self.control.step()
        self.assertAlmostEqual(self.control.valid_until, old.completed_at + .2)
        self.deliver(x=85)
        self.assertAlmostEqual(self.control.valid_until, self.now + .2)

    def test_window_end_stops_and_discards_old_result(self):
        self.activate()
        self.deliver()
        old = packet(self.now)
        self.device.iniciar = False
        self.device.replies.append(b'INICIAR:0\n')
        self.control.step()
        self.assertEqual(self.device.command, 's')
        self.assertFalse(self.control.recognition_state()[0])
        self.now += .1
        self.activate()
        self.control.publish(old)
        self.control.step()
        self.assertEqual(self.device.command, 's')
        self.deliver()
        self.assertEqual(self.device.command, 'd')

    def test_directions_and_bottom_mark_object_once_without_ending_window(self):
        self.activate()
        self.control.navigation.target_max_distance_px = 640
        for x,y,command in ((80,100,'d'),(320,100,'w'),(550,100,'a'),(550,390,'s')):
            self.deliver(x=x,y=y)
            self.assertEqual(self.device.command, command)
        self.deliver(x=550,y=390)
        events=[c.kwargs.get('evento') for c in self.log.record.call_args_list]
        self.assertEqual(events.count('objeto_detectado'),1)
        self.assertTrue(self.control.recognition_state()[0])

    def test_slow_inference_does_not_stop_program(self):
        self.activate()
        self.deliver()
        for _ in range(10):
            self.now += .1
            self.control.step()
        self.assertEqual(self.device.command,'s')
        self.assertTrue(self.control.recognition_state()[0])
        self.assertFalse(self.control.stopped.is_set())

    def test_continuous_detection_sends_more_than_five_commands(self):
        self.activate()
        for _ in range(40):
            self.deliver()
        self.assertGreater(self.device.messages.count(b'd\n'), 5)
        self.assertEqual(self.device.command,'d')

    def test_watchdog_notification_does_not_end_recognition(self):
        self.activate()
        self.deliver()
        self.now += .3
        self.device.replies.append(b'TIMEOUT:s\n')
        self.control.step()
        self.assertFalse(self.control.stopped.is_set())
        self.assertEqual(self.device.command,'s')
        self.assertTrue(self.control.recognition_state()[0])

    def test_real_serial_error_is_reported(self):
        self.device.replies.append(b'ERROR:PWM\n')
        self.control.step()
        self.assertTrue(self.control.stopped.is_set())
        self.assertIn('PWM',self.control.shutdown_error)


class OwnershipTest(unittest.TestCase):
    def test_single_writer_and_stop_without_new_inference(self):
        device = FakeSerial()
        owners=[]
        original=device.write
        def write(message):
            owners.append(threading.current_thread().name)
            return original(message)
        device.write=write
        control=AutonomousControl(load_config(),Mock(),'test')
        def wait_for(predicate):
            end=time.monotonic()+2
            while time.monotonic()<end:
                if predicate(): return
                time.sleep(.005)
            self.fail('Estado esperado nao chegou')
        with patch('serial.Serial',return_value=device):
            control.start()
            try:
                wait_for(lambda:control.recognition_state()[0])
                time.sleep(.02)  # O frame deve ter sido capturado depois do gatilho.
                control.publish(packet(time.monotonic()))
                wait_for(lambda:device.command=='d')
                wait_for(lambda:device.command=='s')
                self.assertTrue(control.recognition_state()[0])
            finally:
                control.close()
        self.assertEqual(set(owners),{'controle-uart'})
        self.assertTrue(device.closed)

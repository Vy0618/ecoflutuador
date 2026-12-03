from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ecoflutuador.configuration import load_config
from ecoflutuador.camera import Frame
from ecoflutuador.detection.types import Detection
from ecoflutuador.inference import Result
from ecoflutuador.navigation import Navigation
from ecoflutuador.runtime import Coordinator, run
from ecoflutuador.serial_protocol import SerialProtocol
from test_serial_protocol import Transport


def bottle(x, y=200):
    return Detection('bottle', .9, (x-20, y-20, x+20, y+20))


class NavigationTests(unittest.TestCase):
    def test_directions_and_lower_line_latch(self):
        config = load_config()
        for x, command in ((100, 'd'), (320, 'w'), (540, 'a')):
            nav = Navigation(config)
            self.assertEqual(nav.update([bottle(x)], 640, 480).command, command)
        nav = Navigation(config)
        self.assertFalse(nav.update([bottle(320, 350)], 640, 480).arrived)
        arrived = nav.update([bottle(320, 390)], 640, 480)
        self.assertTrue(arrived.arrived)
        self.assertEqual(arrived.command, 's')
        self.assertEqual(nav.update([bottle(320, 350)], 640, 480).command, 's')
        for _ in range(3):
            nav.update([], 640, 480)
        self.assertEqual(nav.update([bottle(100)], 640, 480).command, 'd')

    def test_target_does_not_jump_to_a_distant_object(self):
        nav = Navigation(load_config())
        nav.update([bottle(100)], 640, 480)
        self.assertIsNone(nav.update([bottle(540)], 640, 480).target)
        self.assertEqual(nav.update([bottle(110), bottle(540)], 640, 480).target.centroid[0], 110)

    def test_hysteresis_avoids_direction_changes_at_border(self):
        nav = Navigation(load_config())
        self.assertEqual(nav.update([bottle(205)], 640, 480).command, 'd')
        self.assertEqual(nav.update([bottle(218)], 640, 480).command, 'd')
        self.assertEqual(nav.update([bottle(240)], 640, 480).command, 'w')


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        self.sequence = 0
        self.config = load_config()
        self.transport = Transport()
        self.link = SerialProtocol('test', serial_factory=lambda *a, **k: self.transport,
                                   clock=lambda: self.now)
        self.addCleanup(self.link.close)
        camera = Mock()
        camera.latest.return_value = None
        self.control = Coordinator(self.config, self.link, camera, clock=lambda: self.now)
        self.transport.rx.extend(b'CONFIG_OK:MOTORES:1\nREADY\nINICIAR:1\n')
        self.control.step()

    def result(self, detections):
        self.sequence += 1
        return Result(self.link.gate.activation_id,
                      Frame(self.sequence, self.now, np.zeros((480, 640, 3), dtype=np.uint8)),
                      self.now, detections)

    def test_hold_from_last_detection_not_first_missing_frame(self):
        self.control.accept(self.result([bottle(100)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'd\n')
        self.now = 1.8
        self.control.accept(self.result([]))
        self.control.step()
        self.assertEqual(self.control.command, 'd')
        self.now = 1.999
        self.control.step()
        self.assertEqual(self.control.command, 'd')
        self.now = 2.001
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.assertTrue(self.link.gate.recognition_enabled)
        self.control.accept(self.result([bottle(110)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'd\n')

    def test_repeated_result_does_not_renew_and_empty_window_continues(self):
        result = self.result([bottle(320)])
        self.control.accept(result)
        for _ in range(60):
            self.now += .02
            self.control.accept(result)
            self.control.step()
        self.assertEqual(self.control.command, 's')
        self.assertTrue(self.link.gate.recognition_enabled)

    def test_empty_results_do_not_end_window(self):
        for _ in range(100):
            self.now += .02
            self.control.accept(self.result([]))
            self.control.step()
        self.assertEqual(self.control.command, 's')
        self.assertTrue(self.link.gate.recognition_enabled)
        self.assertFalse(self.link.failed)

    def test_expiry_and_reactivation_reject_old_detection(self):
        old = self.result([bottle(100)])
        self.control.accept(old)
        self.control.step()
        self.transport.rx.extend(b'INICIAR:0\nINICIAR:1\n')
        self.now += .05
        self.control.step()
        self.control.accept(old)
        self.assertEqual(self.control.command, 's')
        self.assertEqual(self.link.gate.activation_id, 2)

    def test_arrival_reports_once_and_requests_stop(self):
        self.control.accept(self.result([bottle(320, 350)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'w\n')
        self.now += .05
        self.assertTrue(self.control.accept(self.result([bottle(320, 390)])))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.now += .05
        self.assertFalse(self.control.accept(self.result([bottle(320, 390)])))
        self.assertTrue(self.link.gate.recognition_enabled)

    def test_slow_inference_cannot_rejuvenate_old_image(self):
        result = self.result([bottle(320)])
        self.now += 1.1
        from dataclasses import replace
        self.control.accept(replace(result, completed_at=self.now))
        self.control.step()
        self.assertEqual(self.control.command, 's')
        self.assertNotIn(b'w\n', self.transport.tx)

    def test_deadline_rechecked_after_serial_poll(self):
        original_poll = self.link.poll
        def delayed_poll():
            original_poll()
            self.now += .3
        self.link.poll = delayed_poll
        self.link.send('w', activation_id=1, valid_until=self.now + .2)
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.assertNotIn(b'w\n', self.transport.tx)

    def test_configured_hold_reaches_serial_and_missing_frames_do_not_shorten_it(self):
        for hold_ms in (500, 1000, 1500):
            with self.subTest(hold_ms=hold_ms):
                self.config['navigation']['target_hold_ms'] = hold_ms
                start = self.now
                self.control.accept(self.result([bottle(320)]))
                self.control.step()
                for index in range(1, 5):
                    self.now = start + hold_ms / 1000 * index / 5
                    self.control.accept(self.result([]))
                    self.control.step()
                    self.assertEqual(self.transport.tx[-1], b'w\n')
                self.now = start + hold_ms / 1000 + .001
                self.control.step()
                self.assertEqual(self.transport.tx[-1], b's\n')

    def test_run_consumes_ready_result_before_sending_expired_command(self):
        # No terceiro ciclo, o prazo inicial venceu mas há resultado fresco
        # aguardando consumo. Não deve sair um s entre os dois comandos w.
        self.config['display']['enabled'] = False
        camera = Mock()
        camera.latest.return_value = None
        ticks = []

        def sleep(seconds):
            ticks.append(list(self.transport.tx))
            self.now += .5005

        with patch('ecoflutuador.runtime.Recognition') as recognition:
            initial = self.result([bottle(320)])
            recognition.return_value.step.side_effect = lambda snapshot: (
                initial if self.now < 2 else self.result([bottle(320)]))
            self.transport.tx.clear()
            run(self.config, duration=1.1, link_factory=lambda *a, **k: self.link,
                camera_factory=lambda settings: camera, clock=lambda: self.now,
                sleep=sleep, report=lambda message: None)
        self.assertEqual(len(ticks), 3)
        self.assertEqual(ticks[1][-1], b'w\n')
        self.assertEqual(ticks[2][-1], b'w\n')
        self.assertEqual(ticks[0], [b'w\n'])
        self.assertNotIn(b's\n', ticks[2])
        self.assertEqual(self.transport.tx[-1], b's\n')  # Encerramento.

    def test_window_ending_between_result_and_send_prevents_movement(self):
        self.control.step(send_commands=False)
        self.control.accept(self.result([bottle(320)]))
        self.transport.tx.clear()
        self.transport.rx.extend(b'INICIAR:0\n')
        self.control.send_pending()
        self.assertNotIn(b'w\n', self.transport.tx)
        self.assertEqual(self.control.command, 's')

    def test_diagnostics_explain_old_images_and_lost_association(self):
        from dataclasses import replace
        messages = []
        self.control.diagnostic = messages.append
        self.control.accept(self.result([bottle(100)]))
        self.now += .1
        self.control.accept(self.result([bottle(540)]))
        self.assertIn('ausente/sem associação', messages[-1])
        self.assertEqual(self.control.command, 'd')
        old = self.result([bottle(100)])
        self.now += 1.1
        self.control.accept(replace(old, completed_at=self.now))
        self.assertIn('imagem antiga', messages[-1])


if __name__ == '__main__':
    unittest.main()

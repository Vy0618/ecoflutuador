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
        now = 0.0
        nav = Navigation(config, clock=lambda: now)
        self.assertFalse(nav.update([bottle(320, 350)], 640, 480).arrived)
        arrived = nav.update([bottle(320, 390)], 640, 480)
        self.assertTrue(arrived.arrived)
        self.assertEqual(arrived.command, 's')
        self.assertEqual(nav.update([bottle(320, 350)], 640, 480).command, 's')
        now = config['navigation']['target_reacquire_ms'] / 1000
        self.assertEqual(nav.update([bottle(100)], 640, 480).command, 's')
        self.assertTrue(nav.arrived)

    def test_target_does_not_jump_to_a_distant_object(self):
        nav = Navigation(load_config())
        nav.update([bottle(100)], 640, 480)
        self.assertIsNone(nav.update([bottle(540)], 640, 480).target)
        self.assertEqual(nav.update([bottle(110), bottle(540)], 640, 480).target.centroid[0], 110)

    def test_hysteresis_avoids_direction_changes_at_border(self):
        config = load_config()
        config['navigation']['horizontal_smoothing_ms'] = 0
        nav = Navigation(config)
        self.assertEqual(nav.update([bottle(205)], 640, 480).command, 'd')
        self.assertEqual(nav.update([bottle(218)], 640, 480).command, 'd')
        self.assertEqual(nav.update([bottle(240)], 640, 480).command, 'w')

    def test_distance_grows_with_capture_interval_and_has_a_cap(self):
        for elapsed, x, accepted in ((.1, 210, False), (.5, 210, True),
                                      (1.5, 281, False), (1.5, 280, True)):
            with self.subTest(elapsed=elapsed, x=x):
                now = 0.0
                nav = Navigation(load_config(), clock=lambda: now)
                nav.update([bottle(100)], 640, 480, captured_at=0)
                now = elapsed
                decision = nav.update([bottle(x)], 640, 480, captured_at=elapsed)
                self.assertEqual(decision.target is not None, accepted)

    def test_inference_delay_does_not_expand_capture_distance(self):
        now = 0.0
        nav = Navigation(load_config(), clock=lambda: now)
        nav.update([bottle(100)], 640, 480, captured_at=0)
        now = .8
        decision = nav.update([bottle(210)], 640, 480, captured_at=.1)
        self.assertIsNone(decision.target)
        self.assertEqual(nav.last_capture_at, 0)

    def test_size_change_rejects_nearby_different_object(self):
        nav = Navigation(load_config())
        original = bottle(100)
        nav.update([original], 640, 480)
        large = Detection('bottle', .99, (40, 140, 160, 260))
        selected = nav.update([large, bottle(120)], 640, 480)
        self.assertEqual(selected.target, bottle(120))

    def test_combined_score_can_prefer_consistent_size_over_nearest_center(self):
        nav = Navigation(load_config(), clock=lambda: 0)
        nav.update([bottle(100)], 640, 480)
        twice_size = Detection('bottle', .99, (60, 160, 140, 240))
        decision = nav.update([twice_size, bottle(120)], 640, 480)
        self.assertEqual(decision.target, bottle(120))

    def test_out_of_order_capture_does_not_update_target(self):
        nav = Navigation(load_config(), clock=lambda: 1)
        nav.update([bottle(100)], 640, 480, captured_at=.8)
        decision = nav.update([bottle(110)], 640, 480, captured_at=.7)
        self.assertIsNone(decision.target)
        self.assertEqual(nav.target, bottle(100))
        self.assertEqual(nav.last_capture_at, .8)

    def test_moderate_size_change_is_allowed(self):
        nav = Navigation(load_config())
        nav.update([bottle(100)], 640, 480)
        larger = Detection('bottle', .9, (80, 170, 140, 230))
        self.assertEqual(nav.update([larger], 640, 480).target, larger)

    def test_ambiguity_preserves_target_and_timestamps_regardless_of_order(self):
        for candidates in ([bottle(90), bottle(110)], [bottle(110), bottle(90)]):
            now = 0.0
            nav = Navigation(load_config(), clock=lambda: now)
            original = bottle(100)
            nav.update([original], 640, 480)
            now = .2
            decision = nav.update(candidates, 640, 480)
            self.assertEqual(decision.association, 'ambígua')
            self.assertIsNone(decision.target)
            self.assertEqual(nav.target, original)
            self.assertEqual(nav.last_associated_at, 0)
            self.assertEqual(nav.last_capture_at, 0)

    def test_invalid_boxes_and_other_classes_cannot_replace_target(self):
        nav = Navigation(load_config())
        nav.update([bottle(100)], 640, 480)
        candidates = [Detection('bottle', .9, (100, 200, 100, 220)),
                      Detection('bottle', .9, (float('nan'), 180, 120, 220)),
                      Detection('cell phone', .9, (80, 180, 120, 220))]
        self.assertIsNone(nav.update(candidates, 640, 480).target)


    def test_final_approach_accepts_growth_using_capture_time(self):
        for elapsed, accepted in ((.01, False), (.1, True)):
            now = 1.0
            nav = Navigation(load_config(), clock=lambda: now)
            nav.update([bottle(320, 350)], 640, 480, captured_at=1.0)
            now = 1.5  # Demora da inferência não aumenta a tolerância.
            close = Detection('bottle', .9, (270, 340, 370, 440))
            decision = nav.update([close], 640, 480, captured_at=1.0 + elapsed)
            self.assertEqual(decision.arrived, accepted)
            if accepted:
                self.assertEqual(decision.command, 's')

    def test_final_approach_does_not_accept_arbitrary_large_or_sideways_box(self):
        boxes = [(220, 280, 420, 480),  # Tamanho muito grande.
                 (300, 340, 400, 440),  # Desalinhamento horizontal.
                 (270, 390, 370, 490)]  # Sem sobreposição.
        for box in boxes:
            now = 1.0
            nav = Navigation(load_config(), clock=lambda: now)
            nav.update([bottle(320, 350)], 640, 480)
            now = 1.2
            self.assertIsNone(nav.update([Detection('bottle', .9, box)], 640, 480).target)

    def test_final_approach_preserves_ambiguity_rejection(self):
        now = 1.0
        nav = Navigation(load_config(), clock=lambda: now)
        nav.update([bottle(320, 350)], 640, 480)
        now = 1.2
        boxes = [Detection('bottle', .9, (265, 340, 365, 440)),
                 Detection('bottle', .9, (275, 340, 375, 440))]
        decision = nav.update(boxes, 640, 480)
        self.assertEqual(decision.association, 'ambígua')
        self.assertFalse(nav.arrived)


class DirectionStabilityTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.config = load_config()
        self.nav = Navigation(self.config, clock=lambda: self.now)

    def update(self, x, *, dt=.05, y=200):
        self.now += dt
        return self.nav.update([bottle(x, y)], 640, 480, captured_at=self.now)

    def test_filter_reduces_border_oscillation_beyond_hysteresis(self):
        raw_config = load_config()
        raw_config['navigation']['horizontal_smoothing_ms'] = 0
        raw = Navigation(raw_config, clock=lambda: self.now)
        filtered_commands, raw_commands = [], []
        for x in [235] + [190, 235] * 5:
            filtered_commands.append(self.update(x).command)
            raw_commands.append(raw.update([bottle(x)], 640, 480).command)
        self.assertEqual(set(filtered_commands), {'w'})
        self.assertEqual(set(raw_commands), {'w', 'd'})

    def test_right_border_has_the_same_stabilization(self):
        commands = [self.update(x).command for x in [405] + [450, 405] * 5]
        self.assertEqual(set(commands), {'w'})
        self.assertEqual(self.update(450, dt=.3).command, 'a')

    def test_sustained_change_crosses_border_without_waiting_for_hold(self):
        self.update(235)
        self.assertEqual(self.update(190).command, 'w')
        self.assertEqual(self.update(190, dt=.2).command, 'd')

    def test_large_correction_limits_position_lag(self):
        self.update(320)
        self.update(240, dt=.02)
        decision = self.update(160, dt=.02)
        self.assertEqual(decision.command, 'd')
        self.assertLessEqual(abs(self.nav.steering_x_ratio * 640 - 160), 32.00001)
        self.assertEqual(self.nav.target.centroid[0], 160)

    def test_filter_uses_capture_interval_not_processing_delay(self):
        self.update(235)
        previous_capture = self.now
        self.now += .8
        result = self.nav.update([bottle(190)], 640, 480,
                                 captured_at=previous_capture + .05)
        self.assertEqual(result.command, 'w')
        self.assertGreater(self.nav.steering_x_ratio * 640, 194)

    def test_constant_position_response_matches_across_capture_rates(self):
        positions = []
        for steps in (2, 4):
            self.now = 0.0
            nav = Navigation(self.config, clock=lambda: self.now)
            nav.update([bottle(235)], 640, 480)
            for _ in range(steps):
                self.now += .2 / steps
                nav.update([bottle(210)], 640, 480)
            positions.append(nav.steering_x_ratio)
        self.assertAlmostEqual(*positions)

    def test_arrival_stops_immediately_while_horizontal_position_is_filtered(self):
        self.update(235, y=350)
        result = self.update(190, dt=.01, y=390)
        self.assertTrue(result.arrived)
        self.assertEqual(result.command, 's')
        self.assertGreater(self.nav.steering_x_ratio * 640, 190)

    def test_no_detection_or_ambiguity_does_not_move_filter(self):
        self.update(320)
        previous = self.nav.steering_x_ratio
        self.now += .1
        self.nav.update([], 640, 480)
        decision = self.nav.update([bottle(310), bottle(330)], 640, 480)
        self.assertEqual(decision.association, 'ambígua')
        self.assertEqual(self.nav.steering_x_ratio, previous)

    def test_new_target_after_expiry_has_no_old_filter_history(self):
        self.update(100)
        self.now += self.config['navigation']['target_reacquire_ms'] / 1000
        result = self.nav.update([bottle(540)], 640, 480)
        self.assertEqual(result.command, 'a')
        self.assertAlmostEqual(self.nav.steering_x_ratio * 640, 540)

    def test_zero_smoothing_uses_current_position(self):
        self.config['navigation']['horizontal_smoothing_ms'] = 0
        self.nav = Navigation(self.config, clock=lambda: self.now)
        self.update(235)
        self.assertEqual(self.update(190).command, 'd')
        self.assertAlmostEqual(self.nav.steering_x_ratio * 640, 190)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        self.sequence = 0
        self.config = load_config()
        self.config['navigation']['target_hold_ms'] = 1000
        self.config['navigation']['max_result_age_ms'] = 1000
        self.config['navigation']['target_reacquire_ms'] = 2000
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

    def test_long_hold_does_not_allow_old_image(self):
        from dataclasses import replace
        self.config['navigation']['target_hold_ms'] = 3000
        self.config['navigation']['max_result_age_ms'] = 200
        old = self.result([bottle(100)])
        self.now += .2
        self.now += .001
        self.control.accept(replace(old, completed_at=self.now))
        self.assertIsNone(self.control.navigation.target)
        self.assertEqual(self.control.command, 's')

    def test_image_age_can_exceed_hold_if_inference_just_completed(self):
        from dataclasses import replace
        self.config['navigation']['max_result_age_ms'] = 1500
        self.config['navigation']['target_hold_ms'] = 200
        result = self.result([bottle(100)])
        self.now += .5
        self.control.accept(replace(result, completed_at=self.now))
        self.assertEqual(self.control.command, 'd')
        self.now += .201
        self.control.step()
        self.assertEqual(self.control.command, 's')
        self.assertIsNotNone(self.control.navigation.target)

    def test_target_expires_without_results_after_command_stops(self):
        self.control.accept(self.result([bottle(100)]))
        for _ in range(10):
            self.now += .05
            self.control.accept(self.result([]))
        self.assertIsNotNone(self.control.navigation.target)
        self.now = 2.001
        self.control.step()
        self.assertEqual(self.control.command, 's')
        self.assertIsNotNone(self.control.navigation.target)
        self.now = 3.0
        self.control.step()
        self.assertIsNone(self.control.navigation.target)
        self.assertEqual(self.control.command, 's')
        self.control.accept(self.result([bottle(540)]))
        self.assertEqual(self.control.command, 'a')

    def test_reassociation_renews_target_timeout_but_repeated_result_does_not(self):
        self.control.accept(self.result([bottle(100)]))
        self.now = 2.5
        new = self.result([bottle(110)])
        self.control.accept(new)
        self.now = 3.1
        self.control.step()
        self.assertIsNotNone(self.control.navigation.target)
        self.now = 4.5
        self.control.accept(new)
        self.control.step()
        self.assertIsNone(self.control.navigation.target)

    def test_expiring_target_does_not_extend_or_shorten_command_deadline(self):
        self.config['navigation']['target_hold_ms'] = 3000
        self.control.accept(self.result([bottle(100)]))
        self.now = 3.0
        self.control.step()
        self.assertIsNone(self.control.navigation.target)
        self.assertEqual(self.control.command, 'd')
        self.now = 4.0
        self.control.step()
        self.assertEqual(self.control.command, 's')

    def test_filtered_direction_reaches_serial_and_window_end_still_stops(self):
        for x in [235] + [190, 235] * 3:
            self.now += .05
            self.control.accept(self.result([bottle(x)]))
            self.control.step()
            self.assertEqual(self.transport.tx[-1], b'w\n')
        self.now += .2
        self.control.accept(self.result([bottle(190)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'd\n')
        self.transport.rx.extend(b'INICIAR:0\n')
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.assertIsNone(self.control.navigation.steering_x_ratio)

    def test_ambiguous_detections_do_not_change_or_renew_serial_command(self):
        messages = []
        self.control.diagnostic = messages.append
        self.control.accept(self.result([bottle(320)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'w\n')
        self.now = 1.9
        self.control.accept(self.result([bottle(310), bottle(330)]))
        self.control.step()
        self.assertEqual(self.control.command, 'w')
        self.assertTrue(any('associacao=ambígua' in message for message in messages))
        self.now = 2.001
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.assertEqual(self.control.navigation.last_associated_at, 1.0)
        self.control.accept(self.result([bottle(325)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'w\n')


    def test_arrival_remains_stopped_after_expiry_until_new_window(self):
        self.control.accept(self.result([bottle(320, 350)]))
        self.now += .1
        self.assertTrue(self.control.accept(self.result([bottle(320, 390)])))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.now += 2.1
        self.control.step()
        self.assertIsNone(self.control.navigation.target)
        self.assertTrue(self.control.navigation.arrived)
        self.assertFalse(self.control.accept(self.result([bottle(320, 200)])))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.transport.rx.extend(b'INICIAR:0\nINICIAR:1\n')
        self.control.step()
        self.assertFalse(self.control.navigation.arrived)
        self.now += .1
        self.control.accept(self.result([bottle(320, 200)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'w\n')

    def test_final_approach_growth_sends_stop_in_same_cycle(self):
        self.control.accept(self.result([bottle(320, 350)]))
        self.control.step()
        self.now += .1
        close = Detection('bottle', .9, (270, 340, 370, 440))
        self.assertTrue(self.control.accept(self.result([close])))
        self.control.send_pending()
        self.assertEqual(self.transport.tx[-1], b's\n')

    def test_delayed_result_updates_tracking_without_restarting_motion(self):
        from dataclasses import replace
        self.config['navigation']['target_hold_ms'] = 200
        self.control.accept(self.result([bottle(100)]))
        self.control.step()
        self.now += .1
        delayed = self.result([bottle(110)])
        self.now += .3
        self.control.accept(delayed)
        self.control.step()
        self.assertEqual(self.control.navigation.target, bottle(110))
        self.assertEqual(self.control.navigation.last_associated_at, delayed.completed_at)
        self.assertEqual(self.transport.tx[-1], b's\n')
        self.assertEqual(self.control._valid_until, 1.2)
        self.now += .1
        self.control.accept(self.result([bottle(120)]))
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b'd\n')

    def test_arrival_is_registered_even_when_result_movement_deadline_expired(self):
        self.config['navigation']['target_hold_ms'] = 200
        self.control.accept(self.result([bottle(320, 350)]))
        self.now += .1
        delayed = self.result([bottle(320, 390)])
        self.now += .3
        self.assertTrue(self.control.accept(delayed))
        self.assertTrue(self.control.navigation.arrived)
        self.control.step()
        self.assertEqual(self.transport.tx[-1], b's\n')


if __name__ == '__main__':
    unittest.main()

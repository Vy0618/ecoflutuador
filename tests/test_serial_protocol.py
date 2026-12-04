from pathlib import Path
import os
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ecoflutuador.serial_protocol import SerialProtocol


class Transport:
    def __init__(self):
        self.rx = bytearray()
        self.tx = []
        self.closed = False
        self.partial_write = False

    def reset_input_buffer(self):
        self.rx.clear()

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, size):
        data = bytes(self.rx[:size])
        del self.rx[:size]
        return data

    def write(self, data):
        self.tx.append(data)
        return 1 if self.partial_write else len(data)

    def close(self):
        self.closed = True


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.transport = Transport()
        self.options = None

        def factory(*args, **kwargs):
            self.options = (args, kwargs)
            return self.transport

        self.link = SerialProtocol("test", serial_factory=factory, clock=lambda: self.now)
        self.addCleanup(self.link.close)

    def receive(self, data):
        self.transport.rx.extend(data)
        return self.link.poll()

    def activate(self):
        self.receive(b"CONFIG_OK:MOTORES:1\nARMING\nREADY\nINICIAR:1\n")
        return self.link.gate.activation_id

    def test_startup_requires_correct_configuration_and_ready(self):
        expected = {"timeout": 0, "write_timeout": .1}
        if os.name == 'posix':
            expected['exclusive'] = True
        self.assertEqual(self.options, (("test", 115200), expected))
        self.assertEqual(self.transport.tx, [b"s\n", b"CONFIG:MOTORES:1\n"])
        self.receive(b"READY\nINICIAR:1\n")
        self.assertFalse(self.link.ready)
        self.assertFalse(self.link.send("w", activation_id=0))
        self.receive(b"CONFIG_OK:MOTORES:1\n")
        self.assertFalse(self.link.ready)
        self.receive(b"READY\n")
        self.assertTrue(self.link.ready)
        self.assertFalse(self.link.gate.recognition_enabled)
        self.receive(b"INICIAR:1\n")
        self.assertTrue(self.link.gate.recognition_enabled)

    @unittest.skipUnless(os.name == 'posix', 'Pseudoterminal requer POSIX')
    def test_port_excludes_second_instance_and_can_be_reopened(self):
        import os
        import pty
        import serial
        master, slave = pty.openpty()
        port = os.ttyname(slave)
        first = None
        try:
            first = SerialProtocol(port)
            with self.assertRaises(serial.SerialException):
                SerialProtocol(port)
            first.close()
            second = SerialProtocol(port)
            second.close()
        finally:
            if first is not None:
                first.close()
            os.close(master)
            os.close(slave)

    def test_fragmented_and_combined_lines(self):
        self.receive(b"CONFIG_OK:MOTO")
        self.receive(b"RES:1\r\nREADY\nINIC")
        self.assertFalse(self.link.gate.recognition_enabled)
        self.receive(b"IAR:1\nINICIAR:1\n")
        self.assertEqual(self.link.gate.activation_id, 1)

    def test_repeated_configuration_ready_does_not_create_new_window(self):
        window = self.activate()
        self.receive(b"CONFIG_OK:MOTORES:1\nREADY\nINICIAR:1\n")
        self.assertTrue(self.link.ready)
        self.assertEqual(self.link.gate.activation_id, window)

    def test_no_ack_for_many_commands_never_blocks_or_expires_recognition(self):
        window = self.activate()
        for i in range(100):
            self.now = i / 10
            self.assertTrue(self.link.send("w", activation_id=window))
        self.assertIsNone(self.link.last_ack)
        self.assertFalse(self.link.failed)
        self.assertTrue(self.link.gate.recognition_enabled)
        self.assertEqual(self.transport.tx.count(b"w\n"), 100)

    def test_late_ack_does_not_reactivate_or_send_old_command(self):
        window = self.activate()
        self.link.send("w", activation_id=window)
        self.receive(b"INICIAR:0\nCMD_OK:w\nTIMEOUT:s\n")
        self.assertFalse(self.link.gate.recognition_enabled)
        self.assertEqual(self.transport.tx[-1], b"s\n")
        self.assertFalse(self.link.send("w", activation_id=window))

    def test_new_window_during_send_rejects_old_decision(self):
        window = self.activate()
        self.transport.rx.extend(b"INICIAR:0\nINICIAR:1\n")
        self.assertFalse(self.link.send("w", activation_id=window))
        self.assertEqual(self.link.gate.activation_id, window + 1)
        self.assertTrue(self.link.send("d", activation_id=window + 1))

    def test_oversized_invalid_and_unknown_lines_resynchronize(self):
        self.activate()
        self.receive(b"x" * 200 + b"INICIAR:0\n\xff\nINICIAR:2\n")
        self.assertTrue(self.link.gate.recognition_enabled)
        self.receive(b"INICIAR:0\n")
        self.assertFalse(self.link.gate.recognition_enabled)

    def test_startup_timeout_stops_and_does_not_authorize_movement(self):
        self.now = 8
        with self.assertRaises(TimeoutError):
            self.link.poll()
        self.assertTrue(self.link.failed)
        self.assertFalse(self.link.gate.movement_allowed)
        self.assertEqual(self.transport.tx[-1], b"s\n")

    def test_boot_requests_configuration_again_without_extending_deadline(self):
        self.now = 7
        self.receive(b"CONFIG_REQUIRED\n")
        self.assertEqual(self.transport.tx[-1], b"CONFIG:MOTORES:1\n")
        self.now = 8
        with self.assertRaises(TimeoutError):
            self.link.poll()

    def test_boot_arming_and_resynchronization_succeed_on_first_connection(self):
        # Os envios iniciais se perdem durante o boot; o firmware pede novamente
        # depois de preparar os ESCs. Um fragmento pede mais uma linha completa.
        self.now = 3.1
        self.receive(b"CONFIG_REQUIRED\n")
        self.receive(b"CONFIG_REQUIRED\n")
        self.assertFalse(self.link.ready)
        self.assertFalse(self.link.gate.movement_allowed)
        self.receive(b"CONFIG_OK:MOTORES:1\nREADY\nINICIAR:0\n")
        self.assertTrue(self.link.ready)
        self.assertFalse(self.link.failed)
        self.assertFalse(self.link.gate.movement_allowed)
        self.assertFalse(self.transport.closed)
        self.assertEqual(self.transport.tx.count(b"CONFIG:MOTORES:1\n"), 3)

    def test_wrong_configuration_is_explicit_error(self):
        with self.assertRaisesRegex(RuntimeError, "Configuração diferente"):
            self.receive(b"CONFIG_OK:OLED:1\n")
        self.assertFalse(self.link.ready)

    def test_firmware_error_stops_and_invalidates_activation(self):
        self.activate()
        with self.assertRaisesRegex(RuntimeError, "ERROR:PWM"):
            self.receive(b"ERROR:PWM\n")
        self.assertFalse(self.link.gate.movement_allowed)
        self.assertEqual(self.transport.tx[-1], b"s\n")

    def test_incomplete_write_is_a_real_error(self):
        window = self.activate()
        self.transport.partial_write = True
        with self.assertRaises(OSError):
            self.link.send("w", activation_id=window)
        self.transport.partial_write = False
        self.assertTrue(self.link.failed)
        self.assertFalse(self.link.gate.movement_allowed)

    def test_other_thread_cannot_write_and_close_needs_no_ack(self):
        errors = []

        def other_thread():
            try:
                self.link.send("s")
            except RuntimeError as error:
                errors.append(str(error))

        thread = threading.Thread(target=other_thread)
        thread.start()
        thread.join()
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(self.transport.tx), 2)
        self.link.close()
        self.assertTrue(self.transport.closed)
        self.assertEqual(self.transport.tx[-1], b"s\n")


if __name__ == "__main__":
    unittest.main()

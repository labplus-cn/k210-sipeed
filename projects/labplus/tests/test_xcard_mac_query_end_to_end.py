"""Exercise camera MAC reads through both host interfaces without mode changes."""
import hashlib
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_protocol_end_to_end import pair
from test_xcard_face_interface import DRIVER, Clock as PollClock, Wire, load_module
from test_xcard_sn_query_end_to_end import Clock


class MacQueryTests(unittest.TestCase):
    def test_uid_derivation_and_validation(self):
        camera = pair('labplus_owl_xcard')[1]
        uid = bytes(range(32))
        machine = SimpleNamespace(unique_id=lambda: uid)
        with patch.dict(sys.modules, {'machine': machine, 'uhashlib': hashlib}):
            address = camera._mac_read_for_query()
            self.assertEqual(address, '62:D7:FC:48:3C:A2')
            self.assertEqual(camera._mac_read_for_query(), address)
            self.assertEqual(int(address[:2], 16) & 3, 2)
            machine.unique_id = lambda: bytes(reversed(uid))
            self.assertNotEqual(camera._mac_read_for_query(), address)
            for invalid in (None, b'', b'\x00' * 32, b'\xff' * 32, 'x' * 32):
                machine.unique_id = lambda: invalid
                with self.subTest(uid=invalid), self.assertRaisesRegex(ValueError, 'invalid chip UID'):
                    camera._mac_read_for_query()
            def fail(): raise OSError('UID unavailable')
            machine.unique_id = fail
            with self.assertRaisesRegex(OSError, 'UID unavailable'):
                camera._mac_read_for_query()

    def test_esp32s3_read_and_failure_preserve_mode(self):
        host, camera, tx, rx, _ = pair('labplus_owl_xcard')
        host.__class__.mac_read.__globals__['time'] = Clock()
        host.mode = camera.k210.mode = 17
        host.cnn_mnist = SimpleNamespace(id=None, max_score=0, lock=False)
        model = camera.cnn_mnist = object()
        machine = SimpleNamespace(unique_id=lambda: bytes(range(32)))
        with patch.dict(sys.modules, {'machine': machine, 'uhashlib': hashlib}):
            self.assertEqual(host.mac_read(), '62:D7:FC:48:3C:A2')
        self.assertEqual(tx.frames[-1][2:5], bytes((1, 1, 0xf7)))
        self.assertEqual(rx.frames[-1][2:5], bytes((3, 1, 0xf7)))
        def fail(): raise ValueError('invalid chip UID')
        camera._mac_read_for_query = fail
        with self.assertRaisesRegex(RuntimeError, 'invalid chip UID'):
            host.mac_read()
        self.assertEqual((host.mode, camera.k210.mode), (17, 17))
        self.assertIs(camera.cnn_mnist, model)
        self.assertTrue(host.connected)
        self.assertFalse(host.cnn_mnist.lock)

    def test_xcard_read_failure_and_timeout_preserve_mode(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_test', DRIVER / 'ai_camera.py')
        from test_mode_initialization import load_camera
        camera, _ = load_camera('labplus_owl_xcard')
        host_wire, camera_wire = Wire(), Wire()
        host_wire.peer, camera_wire.peer = camera_wire, host_wire
        camera.uart = camera_wire
        del camera._uart_read_pending
        host_wire.on_write = camera.uart_handle
        host = driver.AICamera(uart=host_wire, clock=PollClock())
        host.state, host.connected, host.mode = 'ready', True, 5
        camera.k210.mode = 5
        machine = SimpleNamespace(unique_id=lambda: bytes(range(32)))
        with patch.dict(sys.modules, {'machine': machine, 'uhashlib': hashlib}):
            host.mac_read()
            result = None
            for _ in range(10):
                result = host.poll()
                if result: break
        self.assertEqual(result, {'mac': '62:D7:FC:48:3C:A2'})
        def fail(): raise ValueError('invalid chip UID')
        camera._mac_read_for_query = fail
        host.mac_read()
        for _ in range(10):
            host.poll()
            if host.state == 'ready': break
        self.assertIn('invalid chip UID', host.last_error)
        host_wire.on_write = lambda: camera_wire.read()
        host.mac_read(timeout_ms=3000)
        for _ in range(30):
            host.poll()
            if host.state == 'ready': break
        self.assertIn('timed out', host.last_error)
        self.assertEqual((host.mode, camera.k210.mode), (5, 5))
        self.assertTrue(host.connected)


if __name__ == '__main__':
    unittest.main()

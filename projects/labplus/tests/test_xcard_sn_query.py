"""SN queries must not switch or release an active camera mode."""
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera


class SnQueryTests(unittest.TestCase):
    def setUp(self):
        self.camera, _ = load_camera('labplus_owl_xcard')
        self.camera.k210.mode = 17
        self.model = object()
        self.camera.cnn_mnist = self.model

    def query(self, token):
        frame = bytearray((0xaa, 0xbb, 1, 1, 0xf8, *token, 0, 0, 0, 0, 0))
        frame.append(sum(frame) & 255)
        self.camera._uart_rx.extend(frame)
        self.camera.uart_handle()
        result = self.camera.responses[-1]
        self.assertEqual(result[:9], bytes((0xbb, 0xaa, 3, 1, 0xf8, *token, result[8])))
        self.assertEqual(len(result), 22 + result[20])
        self.assertEqual(sum(result[:-1]) & 255, result[-1])
        self.assertEqual(self.camera.k210.mode, 17)
        self.assertIs(self.camera.cnn_mnist, self.model)
        return result[8], result[21:-1].decode('utf-8')

    def test_success_empty_and_utf8(self):
        for sn in ('', 'SN-123', '设备-123'):
            with self.subTest(sn=sn):
                self.camera._sn_read_for_query = lambda: sn
                self.assertEqual(self.query((7, 128, 255)), (1, sn))

    def test_read_failure_and_oversize(self):
        def fail():
            raise OSError(5)
        self.camera._sn_read_for_query = fail
        self.assertEqual(self.query((1, 2, 3)), (0, 'SN read failed'))
        self.camera._sn_read_for_query = lambda: 'a' * 256
        self.assertEqual(self.query((4, 5, 6)), (0, 'SN exceeds 255 bytes'))

    def test_missing_file_is_empty_but_other_io_errors_propagate(self):
        method = self.camera._sn_read_for_query
        def missing(*args):
            raise OSError(2)
        def damaged(*args):
            raise OSError(5)
        with patch.dict(method.__func__.__globals__, {'open': missing}):
            self.assertEqual(method(), '')
        with patch.dict(method.__func__.__globals__, {'open': damaged}):
            with self.assertRaises(OSError):
                method()


if __name__ == '__main__':
    unittest.main()

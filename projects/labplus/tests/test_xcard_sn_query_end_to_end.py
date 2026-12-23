"""Exercise the ESP32-S3 host and XCard K210 SN query together."""
import ast
import unittest
from types import SimpleNamespace

from test_mode_protocol_end_to_end import PROJECT, pair


class Clock:
    def __init__(self):
        self.now = 0

    def ticks_ms(self):
        return self.now

    def ticks_diff(self, a, b):
        return a - b

    def sleep_ms(self, ms):
        self.now += ms

    def sleep(self, seconds):
        self.now += int(seconds * 1000)


class SnEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.host, self.camera, self.tx, self.rx, self.events = pair('labplus_owl_xcard')
        self.host.sn_read.__func__.__globals__['time'] = Clock()
        self.host.mode = self.camera.k210.mode = 17
        self.host.cnn_mnist = SimpleNamespace(id=None, max_score=0, lock=False)
        self.model = object()
        self.camera.cnn_mnist = self.model

    def assert_mode_preserved(self):
        self.assertEqual(self.host.mode, 17)
        self.assertEqual(self.camera.k210.mode, 17)
        self.assertTrue(self.host.connected)
        self.assertIs(self.camera.cnn_mnist, self.model)
        self.assertFalse(self.host.cnn_mnist.lock)
        self.assertFalse(self.host.lock)
        self.assertFalse(self.host._control_guard.locked())
        self.assertEqual(self.events, [])

    def test_success_and_empty_sn(self):
        for sn in ('SN-123', '', '设备-123'):
            with self.subTest(sn=sn):
                self.camera._sn_read_for_query = lambda: sn
                self.assertEqual(self.host.sn_read(), sn)
                self.assert_mode_preserved()
                self.assertEqual(self.tx.frames[-1][2:5], bytes((1, 1, 0xf8)))
                self.assertEqual(self.rx.frames[-1][2:5], bytes((3, 1, 0xf8)))
                self.assertEqual(self.tx.frames[-1][5:8], self.rx.frames[-1][5:8])

    def test_read_failure_preserves_mode(self):
        def fail():
            raise OSError(5)
        self.camera._sn_read_for_query = fail
        with self.assertRaisesRegex(RuntimeError, 'SN read failed'):
            self.host.sn_read()
        self.assert_mode_preserved()

    def test_legacy_camera_times_out_without_switching(self):
        self.tx.on_write = lambda: self.camera.uart.read()
        with self.assertRaisesRegex(RuntimeError, 'SN read timed out'):
            self.host.sn_read()
        self.assert_mode_preserved()

    def test_other_result_and_stale_sn_are_not_lost_or_mistaken(self):
        self.camera._sn_read_for_query = lambda: 'fresh'
        def exchange():
            request = self.tx.frames[-1]
            self.camera.AI_Uart_CMD(1, 17, 2, [7, 98])
            stale = list(request[5:8])
            stale[0] ^= 0xff
            self.camera.AI_Uart_CMD_String(1, 0xf8, stale + [1], str_buf='stale')
            self.camera.uart_handle()
        self.tx.on_write = exchange
        self.assertEqual(self.host.sn_read(), 'fresh')
        self.assertEqual((self.host.cnn_mnist.id, self.host.cnn_mnist.max_score), (7, .98))
        self.assert_mode_preserved()

    def test_factory_mode_keeps_legacy_status_read(self):
        self.host.mode = self.camera.k210.mode = 99
        self.host._factory_status_received = False
        self.host._factory_sn_received = False
        self.camera.AI_Uart_CMD_String(99, 1, [0, 0, 1], str_buf="['legacy-sn']")
        self.assertEqual(self.host.sn_read(), 'legacy-sn')
        self.assertFalse(self.tx.frames)

    def test_xcard_camera_keeps_interleaved_face_result(self):
        path = (PROJECT.parent / 'labplus_mpython_esp32s3/port/file_system/'
                'labplus_Ledong_v2/xcard_camera.py')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'XCardCamera')
        base = SimpleNamespace(SmartCamera=type(self.host), Pin=SimpleNamespace(P15=15, P16=16))
        env = {'_base': base, 'ONLINE': 2, 'FACE_NO_FACE': 0,
               'FACE_UNREGISTERED': 1, 'FACE_REGISTERED': 2,
               'FACE_DATA_USER': 0, 'FACE_DATA_BUILTIN': 1}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), env)
        self.host.__class__ = env['XCardCamera']
        self.host.mode = self.camera.k210.mode = 5
        self.host.fcr = SimpleNamespace(status=None, id=None, max_score=None, lock=False)
        self.camera._sn_read_for_query = lambda: 'face-sn'

        def exchange():
            self.camera.AI_Uart_CMD(1, 5, 3, [2, 1, 88])
            self.camera.uart_handle()

        self.tx.on_write = exchange
        self.assertEqual(self.host.sn_read(), 'face-sn')
        self.assertEqual((self.host.fcr.status, self.host.fcr.id, self.host.fcr.max_score),
                         (2, 1, .88))
        self.assertFalse(self.host.fcr.lock)
        self.assertEqual(self.host.mode, 5)
        self.assertEqual(self.camera.k210.mode, 5)


if __name__ == '__main__':
    unittest.main()

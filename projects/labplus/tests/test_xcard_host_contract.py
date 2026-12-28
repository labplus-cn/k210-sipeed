"""Exercise the XCard polling driver against the K210 UART command handler."""
from io import StringIO
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_xcard_face_interface import DRIVER, Clock, Wire, load_module


class XCardHostContractTests(unittest.TestCase):
    def setUp(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            self.driver = load_module('xcard_host_contract', DRIVER / 'ai_camera.py')
        self.camera, self.env = load_camera('labplus_owl_xcard')
        self.env['lcd'] = self.camera.lcd
        self.env['BUILTIN_TARGET_MODEL_ADDR'] = 0xC50000
        self.created = []

        def model(**kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(flag_add=0, flag_add_class=0, flag_add_sample=0,
                                   flag_train=0, **kwargs)

        for name in ('YOLO_DETECT', 'Face_recognization', 'Self_learning_classifier',
                     'Color', 'KPU_KMODEL', 'CNN_MNIST'):
            self.env[name] = model
        self.host_wire, self.camera_wire = Wire(), Wire()
        self.host_wire.peer, self.camera_wire.peer = self.camera_wire, self.host_wire
        self.camera.uart = self.camera_wire
        del self.camera._uart_read_pending
        self.host_wire.on_write = self.camera.uart_handle
        self.host = self.driver.AICamera(uart=self.host_wire, clock=Clock())
        self.host.state, self.host.connected = 'ready', True

    def wait_ready(self):
        for _ in range(100):
            self.host.poll()
            if self.host.state in ('ready', 'error'):
                break
        self.assertEqual(self.host.state, 'ready', self.host.last_error)

    def test_mode_initialization_and_result_frames(self):
        d = self.driver
        for mode, action, payload, expected in (
            (d.YOLO, 2, [14, 87, 2], {'id': 14, 'label': '人', 'score': .87, 'count': 2}),
            (d.FACE_RECOGNIZE, 3, [2, 1, 88, d.FACE_DATA_BUILTIN],
             {'status': 2, 'id': 1, 'score': .88, 'source': d.FACE_DATA_BUILTIN}),
            (d.SELF_LEARNING, 3, [1, 35], {'id': 1, 'distance': 3.5}),
            (d.COLOR, 3, [2], {'id': 2}),
            (d.KPU_MODEL, 3, [3, 91], {'id': 3, 'score': .91}),
            (d.CNN_MNIST, 2, [7, 98], {'id': 7, 'score': .98}),
        ):
            with self.subTest(mode=mode):
                kwargs = {}
                if mode in (d.FACE_RECOGNIZE, d.SELF_LEARNING, d.COLOR):
                    kwargs['workspace'] = d.OFFLINE
                if mode == d.FACE_RECOGNIZE:
                    kwargs['face_source'] = d.FACE_DATA_BUILTIN
                self.host.set_mode(mode, **kwargs)
                self.wait_ready()
                self.assertEqual((self.host.mode, self.camera.k210.mode), (mode, mode))
                self.host.recognize()
                self.host.poll()
                self.camera.AI_Uart_CMD(1, mode, action, payload)
                self.assertEqual(self.host.poll(), expected)

    def test_sn_query_preserves_active_mode(self):
        self.host.mode = self.camera.k210.mode = self.driver.CNN_MNIST
        self.env['open'] = lambda *args: StringIO('SN-123\n')
        self.host.sn_read()
        result = None
        for _ in range(10):
            result = self.host.poll()
            if result is not None:
                break
        self.assertEqual(result, {'sn': 'SN-123'})
        self.assertEqual((self.host.mode, self.camera.k210.mode),
                         (self.driver.CNN_MNIST, self.driver.CNN_MNIST))
        self.assertTrue(self.host.connected)


if __name__ == '__main__':
    unittest.main()

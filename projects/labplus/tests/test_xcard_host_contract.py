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

    def test_self_learning_threshold_is_fixed_on_both_ends(self):
        d = self.driver
        with self.assertRaises(ValueError):
            self.host.set_mode(d.SELF_LEARNING, threshold=7.5)
        for value in (0, 59, 61, 75, 255):
            packet = [0xaa, 0xbb, 1, 6, 1, 2, 20, 1, value, 0xa5, 0xc7, 2, 0]
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'fixed at 6'):
                self.camera.process_cmd(packet)
        self.assertEqual(self.created, [])
        self.host.set_mode(d.SELF_LEARNING, workspace=d.ONLINE)
        self.wait_ready()
        self.assertEqual(self.created[-1]['threshold'], 6)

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

    def test_identifier_query_during_classifier_training(self):
        d = self.driver
        for workspace in (d.ONLINE, d.OFFLINE):
            for method, key, expected in (('sn_read', 'sn', 'SN-123'),
                                          ('mac_read', 'mac', '02:12:34:56:78:9A')):
                for timing in ('before', 'during', 'after'):
                    with self.subTest(workspace=workspace, method=method, timing=timing):
                        self.setUp()
                        self.host.set_mode(d.SELF_LEARNING, workspace=workspace)
                        self.wait_ready()
                        starts = []
                        self.camera.slc.start_new_training = lambda: starts.append(True)
                        self.camera._sn_read_for_query = lambda: 'SN-123'
                        self.camera._mac_read_for_query = lambda: '02:12:34:56:78:9A'
                        self.host.add_class_images()
                        self.assertEqual(starts, [True])
                        if timing == 'before':
                            self.camera.k210.slc_transaction_status = 2
                            self.camera.AI_Uart_CMD(1, d.SELF_LEARNING, 4, [1])
                        getattr(self.host, method)()
                        if timing == 'during':
                            self.camera.k210.slc_transaction_status = 2
                            self.camera.AI_Uart_CMD(1, d.SELF_LEARNING, 4, [1])
                        result = None
                        for _ in range(10):
                            result = self.host.poll()
                            if result is not None:
                                break
                        self.assertEqual(result, {key: expected})
                        if timing == 'after':
                            self.camera.k210.slc_transaction_status = 2
                            self.camera.AI_Uart_CMD(1, d.SELF_LEARNING, 4, [1])
                        for _ in range(10):
                            if self.host.classifier_saved:
                                break
                            self.host.poll()
                        self.assertIs(self.host.classifier_saved, True)
                        self.assertEqual((self.host.mode, self.camera.k210.mode),
                                         (d.SELF_LEARNING, d.SELF_LEARNING))
                        self.host.recognize()

    def test_classifier_status_retry_failure_and_disconnect(self):
        d = self.driver
        self.host.set_mode(d.SELF_LEARNING, workspace=d.ONLINE)
        self.wait_ready()
        starts = []
        self.camera.slc.start_new_training = lambda: starts.append(True)
        self.host.add_class_images()
        start = self.host_wire.frames[-1]
        self.host_wire.write(start)
        self.assertEqual(starts, [True])
        self.assertEqual(self.camera.k210.slc_transaction_status, 1)

        def fail_training():
            raise OSError('save failed')
        self.camera.slc.train = fail_training
        with self.assertRaisesRegex(OSError, 'save failed'):
            self.camera._train_classifier()
        self.assertEqual(self.camera.k210.slc_transaction_status, 3)
        for _ in range(20):
            self.host.poll()
            if self.host.state == 'error':
                break
        self.assertEqual(self.host.state, 'error')
        self.assertIn('training or save failed', self.host.last_error)
        self.assertIsNone(self.host.classifier_saved)

        self.setUp()
        self.host.set_mode(self.driver.SELF_LEARNING, workspace=self.driver.OFFLINE)
        self.wait_ready()
        self.camera.slc.start_new_training = lambda: None
        self.host.add_class_images()
        self.host_wire.on_write = lambda: self.camera_wire.read()
        self.host._training_last_reply -= 120001
        self.host.poll()
        self.assertEqual(self.host.state, 'error')
        self.assertIn('save status unknown', self.host.last_error)
        self.assertIsNone(self.host.classifier_saved)


if __name__ == '__main__':
    unittest.main()

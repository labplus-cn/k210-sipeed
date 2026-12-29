"""Exercise the XCard hardware-test wrapper against the K210 handler."""
import ast
from contextlib import redirect_stdout
from io import StringIO
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
import test_xcard_classifier_atomic
from test_xcard_face_interface import DRIVER, Clock, Wire, load_module


class TrainingStatusExampleIntegrationTests(unittest.TestCase):
    def test_full_example_cases_on_both_workspaces(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        path = DRIVER.parents[2] / 'docs/ai-camera/examples/xcard-k210-training-status-test.py'
        for case in ('RETRY', 'TIMEOUT', 'VERIFY'):
            for workspace, suffix, other in ((2, 'creative', 'offline'), (1, 'offline', 'creative')):
                with self.subTest(case=case, workspace=workspace):
                    storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                    storage.setUp()
                    try:
                        storage.save(suffix, 'old')
                        storage.save(other, 'other')
                        before_selected = storage.snapshot(suffix)
                        before_other = storage.snapshot(other)
                        device, device_env = load_camera('labplus_owl_xcard')
                        device_env['lcd'] = device.lcd
                        device_env['machine'] = SimpleNamespace(reset=lambda: None)
                        def model(**kwargs):
                            name = 'offline' if kwargs['storage_path'].endswith('offline.classifier') else 'creative'
                            obj = storage.obj(name)
                            obj.load_classifier(obj.storage_path)
                            return obj
                        device_env['Self_learning_classifier'] = model
                        host_wire, device_wire = Wire(), Wire()
                        host_wire.peer, device_wire.peer = device_wire, host_wire
                        host_wire.deinit = lambda: None
                        device.uart = device_wire
                        del device._uart_read_pending
                        host_wire.on_write = device.uart_handle
                        output = StringIO()
                        trained = [False]

                        class TestTime:
                            now = 0
                            def ticks_ms(self): return self.now
                            def ticks_diff(self, a, b): return a - b
                            def sleep_ms(self, ms):
                                self.now += ms
                                obj = getattr(device, 'slc', None)
                                if obj is not None and case == 'RETRY' and obj.flag_add_class and not trained[0]:
                                    trained[0] = True
                                    obj.flag_add_class = 0
                                    obj.classifier.value, obj.flag_train = 'new', 1
                                    device._train_classifier()
                                if device.k210.flag_slc_recognize:
                                    device.k210.flag_slc_recognize = 0
                                    device.AI_Uart_CMD(1, 6, 3, [1, 20])
                        clock = TestTime()
                        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
                            driver = load_module('xcard_example_main_test', DRIVER / 'ai_camera.py')
                        driver.time = clock
                        loops = [0]
                        def should_stop():
                            loops[0] += 1
                            if loops[0] > 15000:
                                raise AssertionError('example did not finish')
                            return '真实识别结果 ID: 1' in output.getvalue()
                        modules = {'time': clock, 'xcard': SimpleNamespace(should_stop=should_stop),
                                   'machine': SimpleNamespace(UART=lambda *a, **kw: host_wire),
                                   'ai_camera': driver, 'ai_camera_protocol': protocol}
                        tree = ast.parse(path.read_text(encoding='utf-8'))
                        for node in tree.body:
                            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                                target = node.targets[0]
                                if isinstance(target, ast.Name) and target.id == 'TEST_CASE':
                                    node.value = ast.Constant(case)
                                elif isinstance(target, ast.Name) and target.id == 'WORKSPACE':
                                    node.value = ast.Constant(workspace)
                        with patch.dict(sys.modules, modules), redirect_stdout(output):
                            exec(compile(ast.fix_missing_locations(tree), str(path), 'exec'), {'__name__': '__main__'})
                        text = output.getvalue()
                        if case == 'RETRY':
                            self.assertTrue(trained[0])
                            self.assertIn('保存确认成功', text)
                            self.assertIn('丢弃训练开始请求: 1', text)
                            self.assertIn('丢弃状态查询: 2', text)
                            self.assertEqual(storage.load(suffix), 'new')
                        elif case == 'TIMEOUT':
                            self.assertIn('状态查询超时符合预期', text)
                            self.assertRegex(text, r'状态查询次数: [1-9]\d* 模拟丢弃: [1-9]\d* 注入旧结果: [1-9]\d*')
                            self.assertEqual(storage.snapshot(suffix), before_selected)
                        else:
                            self.assertIn('真实识别结果 ID: 1', text)
                            self.assertEqual(storage.snapshot(suffix), before_selected)
                        self.assertNotIn('真实识别结果 ID: 0', text)
                        self.assertEqual(storage.snapshot(other), before_other)
                    finally:
                        storage.doCleanups()

    def test_example_retry_against_k210_and_workspace_files(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_example_host_test', DRIVER / 'ai_camera.py')
        path = DRIVER.parents[2] / 'docs/ai-camera/examples/xcard-k210-training-status-test.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'TestUART')
        env = {'FrameParser': protocol.FrameParser, 'OLD_FRAMES_PER_POLL': 4}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), env)
        for workspace, value, other in (('offline', driver.OFFLINE, 'creative'),
                                        ('creative', driver.ONLINE, 'offline')):
            with self.subTest(workspace=workspace):
                storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                storage.setUp()
                try:
                    storage.save(workspace, 'old')
                    storage.save(other, 'other')
                    previous_other = storage.snapshot(other)
                    obj = storage.obj(workspace)
                    camera, _ = load_camera('labplus_owl_xcard')
                    camera.k210.mode, camera.slc = driver.SELF_LEARNING, obj
                    host_wire, camera_wire = Wire(), Wire()
                    host_wire.peer, camera_wire.peer = camera_wire, host_wire
                    camera.uart = camera_wire
                    del camera._uart_read_pending
                    host_wire.on_write = camera.uart_handle
                    wrapper = env['TestUART'](host_wire, 'RETRY')
                    wrapper.enabled = True
                    host = driver.AICamera(uart=wrapper, clock=Clock())
                    host.state, host.connected, host.mode = 'ready', True, driver.SELF_LEARNING
                    host._workspace, host._training_status_supported = value, True
                    host.add_class_images()
                    for _ in range(60):
                        wrapper.inject_old_results()
                        host.poll()
                        if obj.flag_add_class:
                            break
                    self.assertEqual((wrapper.start_dropped, wrapper.query_dropped), (1, 2))
                    self.assertEqual(obj.flag_add_class, 1)
                    self.assertIsNone(host.classifier_saved)
                    obj.flag_add_class = 0
                    obj.classifier.value, obj.flag_train = 'new', 1
                    camera._train_classifier()
                    for _ in range(30):
                        wrapper.inject_old_results()
                        host.poll()
                        if host.classifier_saved:
                            break
                    self.assertIs(host.classifier_saved, True)
                    self.assertGreater(wrapper.old_injected, 0)
                    self.assertEqual(storage.load(workspace), 'new')
                    self.assertEqual(storage.load(other), 'other')
                    self.assertEqual(storage.snapshot(other), previous_other)
                    obj.__del__()
                finally:
                    storage.doCleanups()


if __name__ == '__main__':
    unittest.main()

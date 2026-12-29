"""Run the XCard read-only switching example against the camera command handler."""
import ast
from contextlib import redirect_stdout
from io import StringIO
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_xcard_face_interface import DRIVER, Wire, load_module


class WorkspaceSwitchExampleTests(unittest.TestCase):
    def test_switches_without_starting_training(self):
        path = DRIVER.parents[2] / 'docs/ai-camera/examples/xcard-k210-workspace-switch-test.py'
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        camera, env = load_camera('labplus_owl_xcard')
        env['lcd'] = camera.lcd
        env['machine'] = SimpleNamespace(reset=lambda: None)
        initialized = []
        training = []
        def model(**kwargs):
            initialized.append((kwargs['storage_path'], kwargs['class_num']))
            obj = SimpleNamespace(storage_path=kwargs['storage_path'], flag_add_class=0,
                                  flag_add_sample=0, flag_train=0)
            obj.start_new_training = lambda: training.append(True)
            return obj
        env['Self_learning_classifier'] = model
        host, device = Wire(), Wire()
        host.peer, device.peer = device, host
        host.deinit = lambda: None
        camera.uart = device
        del camera._uart_read_pending
        host.on_write = camera.uart_handle

        class TestTime:
            now = 0
            def ticks_ms(self): return self.now
            def ticks_diff(self, a, b): return a - b
            def sleep_ms(self, ms):
                self.now += ms
                if camera.k210.flag_slc_recognize:
                    camera.k210.flag_slc_recognize = 0
                    camera.AI_Uart_CMD(1, 6, 3, [0, 23])

        clock = TestTime()
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_switch_example_host', DRIVER / 'ai_camera.py')
        driver.time = clock
        modules = {'time': clock, 'xcard': SimpleNamespace(should_stop=lambda: clock.now > 100000),
                   'machine': SimpleNamespace(UART=lambda *a, **k: host), 'ai_camera': driver}
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'OBSERVE_MS':
                node.value = ast.Constant(1000)
        output = StringIO()
        with patch.dict(sys.modules, modules), redirect_stdout(output):
            exec(compile(ast.fix_missing_locations(tree), str(path), 'exec'), {'__name__': '__main__'})
        self.assertEqual(initialized, [('/flash/xcard_slc_creative.classifier', 3),
                                       ('/flash/xcard_slc_offline.classifier', 2)] * 2)
        self.assertEqual(training, [])
        self.assertEqual(output.getvalue().count('本轮观察到的有效 ID:'), 4)
        self.assertIn('预期屏幕标签: 结果1', output.getvalue())


if __name__ == '__main__':
    unittest.main()

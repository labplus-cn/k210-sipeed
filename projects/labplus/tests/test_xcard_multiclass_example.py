"""Exercise the XCard multiclass example against the K210 command handler."""
import ast
from contextlib import redirect_stdout
from io import StringIO
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_xcard_face_interface import DRIVER, Wire, load_module


class MulticlassExampleTests(unittest.TestCase):
    def test_train_read_and_invalid_result(self):
        path = DRIVER.parents[2] / 'docs/ai-camera/examples/xcard-k210-self-learning-multiclass.py'
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        for workspace, class_num, train, invalid in ((2, 3, True, False),
                                                     (1, 4, True, False),
                                                     (1, 4, False, False),
                                                     (2, 3, False, True)):
            with self.subTest(workspace=workspace, class_num=class_num, train=train, invalid=invalid):
                camera, env = load_camera('labplus_owl_xcard')
                env['lcd'] = camera.lcd
                env['machine'] = SimpleNamespace(reset=lambda: None)
                saved = {'creative': 'online-old', 'offline': 'offline-old'}
                started = []
                created = []
                def model(**kwargs):
                    created.append(kwargs)
                    name = 'offline' if kwargs['storage_path'].endswith('offline.classifier') else 'creative'
                    obj = SimpleNamespace(storage_path=kwargs['storage_path'], flag_add_class=0,
                                          flag_add_sample=0, flag_train=0)
                    def start():
                        started.append(name)
                        obj.flag_add_class = 1
                    def finish():
                        obj.flag_train = 0
                        saved[name] = 'new'
                    obj.start_new_training = start
                    obj.train = finish
                    return obj
                env['Self_learning_classifier'] = model
                host_wire, camera_wire = Wire(), Wire()
                host_wire.peer, camera_wire.peer = camera_wire, host_wire
                host_wire.deinit = lambda: None
                camera.uart = camera_wire
                del camera._uart_read_pending
                host_wire.on_write = camera.uart_handle
                output = StringIO()
                values = [254] if invalid else list(range(class_num)) + [255]

                class TestTime:
                    now = 0
                    def ticks_ms(self): return self.now
                    def ticks_diff(self, a, b): return a - b
                    def sleep_ms(self, ms):
                        self.now += ms
                        obj = getattr(camera, 'slc', None)
                        if obj is not None and train and obj.flag_add_class:
                            obj.flag_add_class = 0
                            obj.flag_train = 1
                            camera._train_classifier()
                        if camera.k210.flag_slc_recognize and values:
                            camera.k210.flag_slc_recognize = 0
                            camera.AI_Uart_CMD(1, 6, 3, [values.pop(0), 23])
                clock = TestTime()
                with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
                    driver = load_module('xcard_multiclass_example_host', DRIVER / 'ai_camera.py')
                driver.time = clock
                loops = [0]
                def should_stop():
                    loops[0] += 1
                    if loops[0] > 1000:
                        raise AssertionError('example did not finish')
                    text = output.getvalue()
                    return '主控 ID: None' in text or '异常：返回的类别 ID' in text
                modules = {'time': clock, 'xcard': SimpleNamespace(should_stop=should_stop),
                           'machine': SimpleNamespace(), 'ai_camera': driver}
                modules['machine'].UART = lambda *args, **kwargs: host_wire
                tree = ast.parse(path.read_text(encoding='utf-8'))
                replacements = {'WORKSPACE': workspace, 'CLASS_NUM': class_num, 'TRAIN': train}
                for node in tree.body:
                    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        name = node.targets[0].id
                        if name in replacements:
                            node.value = ast.Constant(replacements[name])
                with patch.dict(sys.modules, modules), redirect_stdout(output):
                    exec(compile(ast.fix_missing_locations(tree), str(path), 'exec'), {'__name__': '__main__'})
                text = output.getvalue()
                self.assertEqual(len(created), 1)
                self.assertEqual(created[0]['class_num'], class_num)
                self.assertEqual(created[0]['sample_num'], 20)
                self.assertEqual(created[0]['storage_path'], '/flash/xcard_slc_{}.classifier'.format(
                    'creative' if workspace == 2 else 'offline'))
                if invalid:
                    self.assertIn('异常：返回的类别 ID 超出范围: 254', text)
                else:
                    for category in range(class_num):
                        self.assertIn('主控 ID: {} 特征距离: 2.3 请核对摄像头标签: 结果{}'.format(
                            category, category + 1), text)
                    self.assertIn('主控 ID: None，距离: None', text)
                    self.assertIn('已观察到的类别 ID 数量: {} / {}'.format(class_num, class_num), text)
                if train:
                    target = 'creative' if workspace == 2 else 'offline'
                    self.assertEqual(started, [target])
                    expected = {'creative': 'online-old', 'offline': 'offline-old'}
                    expected[target] = 'new'
                    self.assertEqual(saved, expected)
                    self.assertIn('训练保存已确认', text)
                else:
                    self.assertEqual(started, [])
                    self.assertEqual(saved, {'creative': 'online-old', 'offline': 'offline-old'})


if __name__ == '__main__':
    unittest.main()

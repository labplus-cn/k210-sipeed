"""Workspace selection, persistence and release on the XCard camera."""
import ast
from pathlib import Path
from types import SimpleNamespace
import gc
import os
import tempfile
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from xcard_record_test_support import mapped_store

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'self_learning_classifier.py'


def fake_stat(files):
    def stat(path):
        if path not in files and path[7:] not in files:
            raise OSError(2, 'not found')
        return ()
    return stat


def load_constants(tree, env):
    for node in tree.body:
        if isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
            exec(compile(ast.Module(body=[node], type_ignores=[]), '<constants>', 'exec'), env)


def classifier_class(files):
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
    env = {'gc': gc, 'os': SimpleNamespace(stat=fake_stat(files)),
           'time': SimpleNamespace(sleep_ms=lambda ms: None, ticks_ms=lambda: 1000,
                                   ticks_diff=lambda a, b: a - b),
           'Draw_CJK_String': lambda *a, **kw: None,
           'PROMPT_TEXT_COLOR': (255, 255, 0)}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(SOURCE), 'exec'), env)
    return env['Self_learning_classifier']


class WorkspaceTests(unittest.TestCase):
    def test_packaged_builtin_faces_load_as_feature_buffers(self):
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'face_recognization.py'
        database = PROJECT / 'spiffs' / 'owl_xcard' / 'xcard_face_builtin.txt'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        env = {'time': SimpleNamespace(sleep_ms=lambda _: None),
               'open': lambda path, mode: database.open(mode)}
        load_constants(tree, env)
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Face_recognization')
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
        obj = object.__new__(env['Face_recognization'])
        obj.builtin_ftrs = []
        obj.load_builtin_data()
        self.assertTrue(obj.builtin_ftrs)
        self.assertTrue(all(isinstance(record, bytearray) for record in obj.builtin_ftrs))
        self.assertEqual(len({len(record) for record in obj.builtin_ftrs}), 1)

    def test_classifier_screen_labels_follow_registration_order(self):
        cls = classifier_class(set())
        obj = object.__new__(cls)
        messages = []
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj.key = SimpleNamespace(value=lambda: 0)
        obj.lcd = SimpleNamespace(display=lambda image: None)
        obj._show_message = messages.append
        obj.class_num, obj.threshold, obj.trained = 3, 6, True
        obj._class_press_seq, obj._class_press_handled = 1, 0
        obj._sample_press_seq = obj._sample_press_handled = 0
        obj._capture_feedback = None
        obj.model, obj.kpu = None, None
        obj.classifier = SimpleNamespace(add_class_img=lambda image: 0,
                                         predict=lambda image: (0, 2))
        obj.add_class_img()
        self.assertEqual(messages.pop(), '已添加结果1')
        for index in (0, 1, 2, 254):
            obj.classifier.predict = lambda image, value=index: (value, 2)
            self.assertEqual(obj.predict(), (index, 2))
            self.assertEqual(messages.pop(), '结果{}'.format(index + 1))
        obj.classifier.predict = lambda image: (-1, 8)
        self.assertEqual(obj.predict(), (None, None))
        self.assertEqual(messages.pop(), '检测中')

    def test_face_builtin_and_user_files_remain_separate(self):
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'face_recognization.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
        load_constants(tree, env)
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Face_recognization')
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
        cls = env['Face_recognization']
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            def mapped_open(path, *args, **kwargs):
                return original_open(os.path.join(directory, str(path).rsplit('/', 1)[-1]), *args, **kwargs)
            with patch('builtins.open', mapped_open), patch('os.listdir', lambda _: [e.name for e in os.scandir(directory)]), \
                    patch.dict('sys.modules', {'xcard_record_store': mapped_store(directory)}):
                builtin_path = '/flash/xcard_face_builtin.txt'
                with open(builtin_path, 'w') as f:
                    f.write('[9, 9]\n')
                def user(workspace):
                    obj = object.__new__(cls)
                    obj.face_source = 0
                    obj.face_num = 1
                    obj.record_path = '/flash/xcard_face_' + workspace + '.txt'
                    obj.record_ftrs = []
                    obj.init_data()
                    obj.load_data()
                    return obj
                offline, online = user('offline'), user('creative')
                offline.save_data([1, 1])
                online.save_data([2, 2])
                builtin = object.__new__(cls)
                builtin.face_source = 1
                builtin.builtin_ftrs = []
                builtin.load_builtin_data()
                self.assertEqual(builtin.builtin_ftrs, [[9, 9]])
                camera, _ = load_camera('labplus_owl_xcard')
                camera.fac = builtin
                with self.assertRaises(RuntimeError):
                    camera.process_cmd([0xaa, 0xbb, 1, 5, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0])
                offline.clear_data()
                offline.save_data([3, 3])
                self.assertEqual(user('offline').record_ftrs, [[3, 3]])
                self.assertEqual(user('creative').record_ftrs, [[2, 2]])
                builtin.builtin_ftrs = []
                builtin.load_builtin_data()
                self.assertEqual(builtin.builtin_ftrs, [[9, 9]])

    def test_face_registration_shows_one_status_and_rejects_duplicate(self):
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'face_recognization.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Face_recognization')
        messages, stored = [], []
        now = [1000]
        env = {'gc': gc, 'time': SimpleNamespace(sleep_ms=lambda _: None, sleep=lambda _: None,
                                                 ticks_ms=lambda: now[0], ticks_diff=lambda a, b: a - b),
               'Draw_CJK_String': lambda text, *a, **kw: messages.append(text),
               'Draw_Prompt_Line': lambda text, *a, **kw: messages.append(text) or 30,
               'PROMPT_TEXT_COLOR': (255, 204, 0),
               'image': SimpleNamespace(get_affine_transform=lambda *a: None,
                                        warp_affine_ai=lambda *a: None)}
        load_constants(tree, env)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
        obj = object.__new__(env['Face_recognization'])
        obj.record_ftrs, obj.tmp_num, obj.face_num, obj.accuracy = [], 0, 2, 80
        obj._face_press_sequence, obj._face_press_handled = 0, 0
        obj._face_press_last_ms, obj.flag_add = None, 1
        obj.clock = SimpleNamespace(tick=lambda: None)
        obj.key = SimpleNamespace(value=lambda: 0)
        obj.lcd = SimpleNamespace(display=lambda _: None)
        obj.save_data = stored.append
        obj.dst_point = []
        obj.img_face = SimpleNamespace(ai_to_pix=lambda: None)
        crop = SimpleNamespace(pix_to_ai=lambda: None)
        frame = SimpleNamespace(draw_rectangle=lambda *a: None, draw_circle=lambda *a: None,
                                cut=lambda *a: SimpleNamespace(resize=lambda *a: crop))
        obj.sensor = SimpleNamespace(snapshot=lambda: frame)
        face = SimpleNamespace(rect=lambda: (0, 0, 1, 1), x=lambda: 0, y=lambda: 0,
                               w=lambda: 1, h=lambda: 1)
        obj.task_fd, obj.task_ld, obj.task_fe = 'fd', 'ld', 'fe'
        feature = ['A']
        obj.kpu = SimpleNamespace(run_yolo2=lambda *a: [face], forward=lambda *a: [0] * 10,
                                  face_encode=lambda _: feature[0],
                                  face_compare=lambda a, b: 95 if a == b else 10,
                                  deinit=lambda _: None)
        obj._face_button_irq(None)
        obj._face_button_irq(None)
        obj.add_face()
        self.assertEqual(stored, ['A'])
        self.assertEqual(messages, ['按S1键添加人脸数据', '已标注'])
        messages.clear()
        obj.add_face()
        self.assertEqual(stored, ['A'])
        self.assertEqual(messages, ['按S1键添加人脸数据', '已标注'])
        messages.clear()
        feature[0] = 'B'
        now[0] += 250
        obj._face_button_irq(None)
        obj.add_face()
        self.assertEqual(stored, ['A', 'B'])
        self.assertEqual(obj.flag_add, 2)
        self.assertEqual(messages, ['按S1键添加人脸数据', '已标注'])
        obj.__del__()

    def test_face_result_requires_three_consecutive_matching_frames(self):
        camera, env = load_camera('labplus_owl_xcard')
        env['FACE_RESULT_REGISTERED'] = 2
        self.assertIsNone(camera._stable_face_result(2, 0, 91))
        self.assertIsNone(camera._stable_face_result(2, 0, 92))
        self.assertEqual(camera._stable_face_result(2, 0, 93), (2, 0, 93))
        self.assertIsNone(camera._stable_face_result(2, 1, 89))
        self.assertIsNone(camera._stable_face_result(1, None, 40))
        self.assertIsNone(camera._stable_face_result(1, None, 42))
        self.assertEqual(camera._stable_face_result(1, None, 41), (1, None, 41))
        self.assertIsNone(camera._stable_face_result(0, None, None))
        self.assertIsNone(camera._stable_face_result(0, None, None))
        self.assertEqual(camera._stable_face_result(0, None, None), (0, None, None))
        self.assertIsNone(camera._stable_face_result(2, 0, 91, source=0))
        self.assertIsNone(camera._stable_face_result(2, 0, 92, source=0))
        self.assertIsNone(camera._stable_face_result(2, 0, 93, source=1))
        self.assertIsNone(camera._stable_face_result(2, 0, 94, source=1))
        self.assertEqual(camera._stable_face_result(2, 0, 95, source=1), (2, 0, 95))
        self.assertEqual(camera.k210.face_candidate_source, 1)

    def test_workspace_rejects_unsupported_training_photo_count(self):
        camera, env = load_camera('labplus_owl_xcard')
        seen = []
        env['Self_learning_classifier'] = lambda **kw: seen.append(kw) or object()
        command = [0xaa, 0xbb, 1, 6, 1, 2, 20, 1, 60, 0xa5, 0xc7, 1, 0, 0]
        for samples in (20, 30, 40):
            command[6] = samples
            camera.process_cmd(command)
            self.assertEqual(seen[-1]['sample_num'], samples)
        command[6] = 18
        with self.assertRaises(ValueError):
            camera.process_cmd(command)
        command[6] = 20
        command[10] = 0
        camera.process_cmd(command)
        self.assertEqual(seen[-1]['sample_num'], 20)

    def test_classifier_retraining_and_exit_keep_other_workspace(self):
        camera, env = load_camera('labplus_owl_xcard')
        env['lcd'] = camera.lcd
        env['UNSUPPORTED_MODE_IDS'] = (2, 8, 10, 12, 13, 14, 15, 16, 20)
        files = {}
        cls = classifier_class(set())
        cls._classifier_exists.__globals__['os'] = SimpleNamespace(
            stat=fake_stat(files))
        class Native:
            def __init__(self, value=None): self.value = value
            def train(self): pass
            def save(self, path): files[path] = self.value
        class Factory:
            def __call__(self, model, classes, samples): return Native()
            def load(self, model, path): return Native(files[path]), 2, 20
        kpu = SimpleNamespace(classifier=Factory(), deinit=lambda _: None)
        def factory(**kwargs):
            obj = object.__new__(cls)
            obj.model, obj.kpu = 'model', kpu
            obj.storage_path = kwargs['storage_path']
            obj.class_num = obj.requested_class_num = kwargs['class_num']
            obj.sample_num = obj.requested_sample_num = kwargs['sample_num']
            obj.flag_add_class = obj.flag_add_sample = obj.flag_train = 0
            obj.classifier = Native()
            obj._save_workspace_classifier = lambda name: obj.classifier.save(name)
            obj.sensor = SimpleNamespace(snapshot=lambda: object())
            obj.lcd = SimpleNamespace(display=lambda _: None)
            if obj._classifier_exists(obj.storage_path):
                obj.load_classifier(obj.storage_path)
            return obj
        env['Self_learning_classifier'] = factory
        packet = lambda slot: [0xaa, 0xbb, 1, 6, 1, 2, 20, 1, 60, 0xa5, 0xc7, slot, 0, 0]
        def train(value):
            camera.process_cmd([0xaa, 0xbb, 1, 6, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0])
            camera.slc.classifier.value = value
            camera.slc.flag_add_class = 0
            camera.slc.flag_train = 1
            camera.slc.train()
        camera._process_uart_frame(packet(1))
        train('offline old')
        camera._process_uart_frame(packet(2))
        train('creative')
        camera._process_uart_frame(packet(1))
        self.assertEqual(camera.slc.classifier.value, 'offline old')
        train('offline new')
        camera.switcherMode(1)
        camera._process_uart_frame(packet(2))
        self.assertEqual(camera.slc.classifier.value, 'creative')
        camera._process_uart_frame(packet(1))
        self.assertEqual(camera.slc.classifier.value, 'offline new')

    def test_face_rerecord_and_exit_keep_other_workspace(self):
        cases = (('face_recognization.py', 'Face_recognization', 5, 'fac',
                  'feature_file_exits', 'record_ftrs', [1, 2], [3, 4], [5, 6]),)
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            def mapped_open(path, *args, **kwargs):
                return original_open(os.path.join(directory, str(path).rsplit('/', 1)[-1]), *args, **kwargs)
            with patch('builtins.open', mapped_open), patch('os.listdir', lambda _: [e.name for e in os.scandir(directory)]), \
                    patch.dict('sys.modules', {'xcard_record_store': mapped_store(directory)}):
                for filename, classname, mode, attr, flag, field, first, second, replacement in cases:
                    with self.subTest(feature=classname):
                        camera, env = load_camera('labplus_owl_xcard')
                        env['lcd'] = camera.lcd
                        env['UNSUPPORTED_MODE_IDS'] = (2, 8, 10, 12, 13, 14, 15, 16, 20)
                        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / filename
                        tree = ast.parse(source.read_text(encoding='utf-8'))
                        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
                        module_env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
                        load_constants(tree, module_env)
                        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), module_env)
                        cls = module_env[classname]
                        def factory(**kwargs):
                            obj = object.__new__(cls)
                            obj.record_path = kwargs['record_path']
                            obj.face_num = 1
                            setattr(obj, flag, 0)
                            setattr(obj, field, [])
                            obj.flag_add = 0
                            obj.init_data()
                            obj.load_data()
                            return obj
                        env[classname] = factory
                        packet = lambda slot: [0xaa, 0xbb, 1, mode, 1, 2, 80, 1, 0, 0, 0xc7, slot, 0, 0]
                        camera._process_uart_frame(packet(1))
                        getattr(camera, attr).save_data(first)
                        camera._process_uart_frame(packet(2))
                        getattr(camera, attr).save_data(second)
                        camera._process_uart_frame(packet(1))
                        self.assertEqual(getattr(getattr(camera, attr), field), [first])
                        camera.process_cmd([0xaa, 0xbb, 1, mode, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0])
                        getattr(camera, attr).save_data(replacement)
                        camera.switcherMode(1)
                        camera._process_uart_frame(packet(2))
                        self.assertEqual(getattr(getattr(camera, attr), field), [second])
                        camera._process_uart_frame(packet(1))
                        self.assertEqual(getattr(getattr(camera, attr), field), [replacement])

    def test_color_switch_rerecord_exit_and_reload_preserve_both_datasets(self):
        camera, env = load_camera('labplus_owl_xcard')
        env['lcd'] = camera.lcd
        env['UNSUPPORTED_MODE_IDS'] = (2, 8, 10, 12, 13, 14, 15, 16, 20)
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'color.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Color')
        color_env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), color_env)
        cls = color_env['Color']
        def color_factory(**kwargs):
            obj = object.__new__(cls)
            obj.record_path = kwargs['record_path']
            obj.read_only = kwargs['read_only']
            obj.color_file_exits = 0
            obj.threshold_list = []
            obj._enrollment_target = 1
            obj.flag_add = 0
            obj.init_data()
            obj.load_data()
            return obj
        env['Color'] = color_factory
        packet = lambda slot: [0xaa, 0xbb, 1, 7, 1, 0, 0, 0, 0, 0, 0xc7, slot, 0, 0]
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            def mapped_open(path, *args, **kwargs):
                return original_open(os.path.join(directory, str(path).rsplit('/', 1)[-1]), *args, **kwargs)
            with patch('builtins.open', mapped_open), patch('os.listdir', lambda _: [e.name for e in os.scandir(directory)]), \
                    patch.dict('sys.modules', {'xcard_record_store': mapped_store(directory)}):
                with mapped_open('/flash/xcard_color_offline.txt', 'w') as f:
                    f.write('(1, 2, 3, 4, 5, 6)\n')
                camera._process_uart_frame(packet(2))
                camera.color.save_data((7, 8, 9, 10, 11, 12))
                camera._process_uart_frame(packet(1))
                self.assertEqual(camera.color.threshold_list, [(1, 2, 3, 4, 5, 6)])
                with self.assertRaises(RuntimeError):
                    camera.process_cmd([0xaa, 0xbb, 1, 7, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0])
                camera._process_uart_frame(packet(2))
                camera.process_cmd([0xaa, 0xbb, 1, 7, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0])
                camera.color.save_data((13, 14, 15, 16, 17, 18))
                camera.switcherMode(1)
                camera._process_uart_frame(packet(2))
                self.assertEqual(camera.color.threshold_list, [(13, 14, 15, 16, 17, 18)])
                camera._process_uart_frame(packet(1))
                self.assertEqual(camera.color.threshold_list, [(1, 2, 3, 4, 5, 6)])

    def test_online_color_write_failure_preserves_offline_file(self):
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'color.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Color')
        env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            offline = os.path.join(directory, 'xcard_color_offline.txt')
            with original_open(offline, 'w') as f:
                f.write('(1, 2, 3, 4, 5, 6)\n')
            def mapped_open(path, mode='r', *args, **kwargs):
                target = os.path.join(directory, str(path).rsplit('/', 1)[-1])
                if target.endswith('xcard_color_creative.txt') and mode == 'a':
                    raise OSError('write failed')
                return original_open(target, mode, *args, **kwargs)
            obj = object.__new__(env['Color'])
            obj.record_path = '/flash/xcard_color_creative.txt'
            obj.read_only = False
            obj.threshold_list, obj.index = [], -1
            obj._enrollment_target = 1
            with original_open(os.path.join(directory, 'xcard_color_creative.txt'), 'w') as f:
                f.write('(2, 3, 4, 5, 6, 7)\n')
            store = mapped_store(directory)
            real_store_open = store.open
            def failing_store_open(path, mode='r', *args, **kwargs):
                if str(path).endswith('.new') and mode == 'wb':
                    raise OSError('write failed')
                return real_store_open(path, mode, *args, **kwargs)
            store.open = failing_store_open
            with patch('builtins.open', mapped_open), patch.dict('sys.modules', {'xcard_record_store': store}):
                obj.clear_data()
                with self.assertRaisesRegex(OSError, 'write failed'):
                    obj.save_data((7, 8, 9, 10, 11, 12))
            with original_open(offline) as f:
                self.assertEqual(f.read(), '(1, 2, 3, 4, 5, 6)\n')

    def test_offline_color_missing_or_empty_fails_without_creating_data(self):
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'color.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        env = {'time': SimpleNamespace(sleep=lambda _: None, sleep_ms=lambda _: None),
               'fm': SimpleNamespace(register=lambda *a, **kw: None,
                                     fpioa=SimpleNamespace(GPIOHS0=0))}
        load_constants(tree, env)
        class GPIO:
            GPIOHS0 = PULL_UP = 0
            def __init__(self, *args): pass
        env['GPIO'] = GPIO
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Color')
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
        sensor = SimpleNamespace(RGB565=1, QVGA=2, reset=lambda **kw: None,
                                 set_pixformat=lambda _: None, set_framesize=lambda _: None,
                                 skip_frames=lambda _: None, run=lambda _: None)
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            target = os.path.join(directory, 'xcard_color_offline.txt')
            def mapped_open(path, *args, **kwargs):
                return original_open(os.path.join(directory, str(path).rsplit('/', 1)[-1]), *args, **kwargs)
            with patch('builtins.open', mapped_open), patch('os.listdir', lambda _: [e.name for e in os.scandir(directory)]):
                with self.assertRaisesRegex(OSError, 'missing'):
                    env['Color'](sensor=sensor, record_path='/flash/xcard_color_offline.txt', read_only=True)
                self.assertFalse(os.path.exists(target))
                with original_open(target, 'w'):
                    pass
                with self.assertRaisesRegex(OSError, 'empty'):
                    env['Color'](sensor=sensor, record_path='/flash/xcard_color_offline.txt', read_only=True)
                self.assertEqual(os.path.getsize(target), 0)

    def test_all_recording_features_select_separate_workspaces(self):
        camera, env = load_camera('labplus_owl_xcard')
        observed = []
        for mode, feature, constructor in ((5, 'face', 'Face_recognization'),
                                           (7, 'color', 'Color')):
            env[constructor] = lambda **kwargs: observed.append(kwargs['record_path']) or object()
            for slot in (1, 2):
                command = [0xaa, 0xbb, 1, mode, 1, 2, 80, 1, 0, 0, 0xc7, slot, 0, 0]
                camera.process_cmd(command)
            self.assertEqual(observed[-2:], ['/flash/xcard_' + feature + '_offline.txt',
                                             '/flash/xcard_' + feature + '_creative.txt'])
            command[10] = 0
            camera.process_cmd(command)
            self.assertIsNone(observed[-1])
            command[10], command[11] = 0xc7, 3
            with self.assertRaises(ValueError):
                camera.process_cmd(command)

    def test_recording_load_and_clear_do_not_touch_other_workspace(self):
        cases = (('face_recognization.py', 'Face_recognization', 'feature_file_exits',
                  'record_ftrs', [1, 2]),
                 ('color.py', 'Color', 'color_file_exits', 'threshold_list', (1, 2, 3, 4, 5, 6)))
        original_open = open
        with tempfile.TemporaryDirectory() as directory:
            def mapped_open(path, *args, **kwargs):
                return original_open(os.path.join(directory, str(path).rsplit('/', 1)[-1]), *args, **kwargs)
            with patch('builtins.open', mapped_open), patch('os.listdir', lambda path: list(os.scandir(directory))):
                # Return names, as MicroPython os.listdir does.
                with patch('os.listdir', lambda path: [entry.name for entry in os.scandir(directory)]):
                    for filename, classname, flag, data_field, value in cases:
                        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / filename
                        tree = ast.parse(source.read_text(encoding='utf-8'))
                        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
                        env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
                        load_constants(tree, env)
                        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
                        cls = env[classname]
                        def make(workspace):
                            obj = object.__new__(cls)
                            obj.record_path = '/flash/' + classname + '_' + workspace + '.txt'
                            obj.read_only = False
                            setattr(obj, flag, 0)
                            setattr(obj, data_field, [])
                            return obj
                        offline, creative = make('offline'), make('creative')
                        offline.index = creative.index = 2
                        offline.init_data()
                        creative.init_data()
                        second = {'Face_recognization': [3, 4],
                                  'Color': (7, 8, 9, 10, 11, 12)}[classname]
                        offline.save_data(value)
                        creative.save_data(second)
                        offline.clear_data()
                        if classname != 'Face_recognization':
                            self.assertEqual(offline.index, -1)
                            self.assertEqual(creative.index, 2)
                        restored = make('creative')
                        restored.init_data()
                        restored.load_data()
                        self.assertEqual(getattr(restored, data_field), [second])
                        offline.save_data(value)
                        creative.clear_data()
                        if classname != 'Face_recognization':
                            self.assertEqual(creative.index, -1)
                        restored_offline = make('offline')
                        restored_offline.init_data()
                        restored_offline.load_data()
                        self.assertEqual(getattr(restored_offline, data_field), [value])
                        if classname == 'Face_recognization':
                            offline.record_ftr = creative.record_ftr = restored.record_ftr = []

    def test_failed_clear_stops_recording_without_starting_new_session(self):
        camera, _ = load_camera('labplus_owl_xcard')
        def fail():
            raise OSError('cannot clear data')
        for mode, attr, flag in ((5, 'fac', 'flag_add'),
                                 (7, 'color', 'flag_color_recognize')):
            obj = SimpleNamespace(flag_add=1, clear_data=fail, record_path='/flash/xcard_color_offline.txt')
            setattr(camera, attr, obj)
            setattr(camera.k210, flag, 1)
            command = [0xaa, 0xbb, 1, mode, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0]
            with self.subTest(mode=mode):
                with self.assertRaises(OSError):
                    camera.process_cmd(command)
                self.assertEqual(obj.flag_add, 0)
                self.assertEqual(getattr(camera.k210, flag), 0)

    def test_invalid_color_count_cannot_clear_existing_data(self):
        camera, _ = load_camera('labplus_owl_xcard')
        calls = []
        camera.color = SimpleNamespace(record_path='/flash/xcard_color_offline.txt',
                                       flag_add=0, clear_data=lambda: calls.append('clear'))
        for count in (0, 4, 255):
            command = [0xaa, 0xbb, 1, 7, 2, count, 0, 0, 0, 0, 0, 0, 0, 0]
            with self.assertRaises(ValueError):
                camera.process_cmd(command)
        self.assertEqual(calls, [])

    def test_workspace_rejects_more_than_two_face_entries(self):
        camera, env = load_camera('labplus_owl_xcard')
        seen = []
        env['Face_recognization'] = lambda **kw: seen.append(kw) or object()
        command = [0xaa, 0xbb, 1, 5, 1, 3, 80, 1, 0, 0, 0xc7, 1, 0, 0]
        with self.assertRaises(ValueError):
            camera.process_cmd(command)
        self.assertEqual(seen, [])
        command[5] = 2
        camera.process_cmd(command)
        self.assertEqual(seen[-1]['face_num'], 2)

    def test_failed_file_clear_keeps_existing_in_memory_records(self):
        for filename, classname, field in (('face_recognization.py', 'Face_recognization', 'record_ftrs'),
                                          ('color.py', 'Color', 'threshold_list')):
            source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / filename
            tree = ast.parse(source.read_text(encoding='utf-8'))
            node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
            env = {'time': SimpleNamespace(sleep_ms=lambda _: None)}
            load_constants(tree, env)
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
            obj = object.__new__(env[classname])
            obj.record_path, obj.index = '/flash/current.txt', 2
            obj.read_only = False
            setattr(obj, field, ['existing'])
            with self.subTest(feature=classname), patch('builtins.open', side_effect=OSError('flash full')):
                with self.assertRaises(OSError):
                    obj.clear_data()
                self.assertEqual(getattr(obj, field), ['existing'])
                self.assertEqual(obj.index, 2)
    def test_uart_initialization_selects_distinct_paths(self):
        camera, env = load_camera('labplus_owl_xcard')
        observed = []
        env['Self_learning_classifier'] = lambda **kw: observed.append(kw) or object()
        for slot in (1, 2):
            command = [0xaa, 0xbb, 1, 6, 1, 2, 20, 1, 60, 0xa5, 0xc7, slot, 0, 0]
            camera.process_cmd(command)
        self.assertEqual([item['storage_path'] for item in observed],
                         ['/flash/xcard_slc_offline.classifier',
                          '/flash/xcard_slc_creative.classifier'])
        command[11] = 3
        with self.assertRaises(ValueError):
            camera.process_cmd(command)
        command[11], command[5] = 1, 3
        camera.process_cmd(command)
        self.assertEqual(observed[-1]['class_num'], 3)
        command[5] = 1
        with self.assertRaises(ValueError):
            camera.process_cmd(command)
        command[10], command[5] = 0, 3
        camera.process_cmd(command)
        self.assertIsNone(observed[-1]['storage_path'])

    def test_uart_dynamic_classifier_counts_for_both_workspaces(self):
        camera, env = load_camera('labplus_owl_xcard')
        seen = []
        env['Self_learning_classifier'] = lambda **kw: seen.append(kw) or object()
        for count, slot in ((2, 1), (3, 1), (4, 2), (255, 2)):
            packet = [0xaa, 0xbb, 1, 6, 1, count, 20, 1, 60, 0xa5, 0xc7, slot, 0]
            packet.append(sum(packet) & 255)
            camera._uart_rx.extend(packet)
            camera.uart_handle()
            self.assertEqual(camera.responses[-1][2:7], bytes((1, 1, 0xfd, 6, 1)))
            self.assertEqual(seen[-1]['class_num'], count)
            self.assertEqual(seen[-1]['storage_path'],
                             '/flash/xcard_slc_%s.classifier' % ('offline' if slot == 1 else 'creative'))

    def test_changed_class_count_keeps_files_until_new_save(self):
        files = {'/flash/xcard_slc_offline.classifier': (2, 'old'),
                 '/flash/xcard_slc_creative.classifier': (4, 'other')}
        cls = classifier_class(set())
        cls._classifier_exists.__globals__['os'] = SimpleNamespace(
            stat=fake_stat(files))
        class Native:
            def __init__(self, count, value): self.count, self.value = count, value
            def train(self): pass
            def save(self, path): files[path] = (self.count, self.value)
        class Factory:
            def __call__(self, model, count, samples): return Native(count, 'fresh')
            def load(self, model, path):
                count, value = files[path]
                return Native(count, value), count, 20
        obj = object.__new__(cls)
        obj.model, obj.storage_path = 'model', '/flash/xcard_slc_offline.classifier'
        obj.classifier = Native(3, 'initial')
        obj.requested_class_num, obj.requested_sample_num = 3, 20
        obj.flag_add_class = obj.flag_add_sample = obj.flag_train = 0
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj.lcd = SimpleNamespace(display=lambda _: None)
        obj.kpu = SimpleNamespace(classifier=Factory(), deinit=lambda _: None)
        messages = []
        obj._show_message = messages.append
        obj._save_workspace_classifier = lambda name: obj.classifier.save(name)
        self.assertFalse(obj.load_classifier(obj.storage_path))
        self.assertFalse(obj.trained)
        self.assertEqual(obj.classifier.count, 3)
        self.assertEqual(files[obj.storage_path], (2, 'old'))
        self.assertIn('重新录入', messages[-1])
        obj.start_new_training()
        obj.classifier.value = 'new'
        obj.train()
        self.assertTrue(obj.trained)
        self.assertEqual(files[obj.storage_path], (3, 'new'))
        self.assertEqual(files['/flash/xcard_slc_creative.classifier'], (4, 'other'))
        self.assertTrue(obj.load_classifier(obj.storage_path))
        self.assertTrue(obj.trained)
        self.assertEqual((obj.class_num, obj.classifier.value), (3, 'new'))
        obj.__del__()

    def test_bidirectional_retraining_and_failed_write_keep_other_workspace(self):
        paths = {'offline': '/flash/xcard_slc_offline.classifier',
                 'creative': '/flash/xcard_slc_creative.classifier'}
        files = {paths['offline']: (2, 'offline-old'),
                 paths['creative']: (2, 'creative-old')}
        cls = classifier_class(set())
        cls._classifier_exists.__globals__['os'] = SimpleNamespace(
            stat=fake_stat(files))

        class Native:
            def __init__(self, count, value):
                self.count, self.value, self.fail = count, value, False
            def train(self):
                if self.fail == 'train':
                    raise OSError('train failed')
            def save(self, path):
                files[path] = (self.count, self.value)
                if self.fail == 'write':
                    raise OSError('partial write')
        class Factory:
            def __call__(self, model, count, samples): return Native(count, 'empty')
            def load(self, model, path):
                count, value = files[path]
                return Native(count, value), count, 20
        def open_workspace(name, count):
            obj = object.__new__(cls)
            obj.model, obj.storage_path = 'model', paths[name]
            obj.classifier = Native(count, 'initial')
            obj.requested_class_num, obj.requested_sample_num = count, 20
            obj.flag_add_class = obj.flag_add_sample = obj.flag_train = 0
            obj.sensor = SimpleNamespace(snapshot=lambda: object())
            obj.lcd = SimpleNamespace(display=lambda _: None)
            obj.kpu = SimpleNamespace(classifier=Factory(), deinit=lambda _: None)
            obj._save_workspace_classifier = lambda path: obj.classifier.save(path)
            obj.load_classifier(obj.storage_path)
            return obj

        for name, other, count in (('creative', 'offline', 3), ('offline', 'creative', 4)):
            with self.subTest(workspace=name):
                before = files[paths[other]]
                obj = open_workspace(name, count)
                self.assertFalse(obj.trained)
                self.assertEqual(files[paths[other]], before)
                obj.start_new_training()
                obj.classifier.value = name + '-new'
                obj.train()
                obj.__del__()
                restored = open_workspace(name, count)
                self.assertEqual((restored.class_num, restored.classifier.value), (count, name + '-new'))
                self.assertEqual(files[paths[other]], before)
                restored.__del__()

        obj = open_workspace('creative', 3)
        offline_before = files[paths['offline']]
        obj.start_new_training()
        obj.flag_train = 1
        obj.classifier.fail = 'train'
        with self.assertRaisesRegex(OSError, 'train failed'):
            obj.train()
        self.assertEqual(obj.flag_train, 0)
        self.assertEqual(files[paths['offline']], offline_before)
        obj.classifier.fail = 'write'
        obj.classifier.value = 'partial'
        with self.assertRaisesRegex(OSError, 'partial write'):
            obj.train()
        self.assertFalse(obj.trained)
        self.assertEqual(files[paths['offline']], offline_before)
        obj.__del__()
        restored = open_workspace('offline', 4)
        self.assertEqual(restored.classifier.value, 'offline-new')
        restored.__del__()

    def test_prediction_requires_trained_or_loaded_classifier(self):
        cls = classifier_class(set())
        calls, messages = [], []
        class Native:
            def train(self): calls.append('train')
            def predict(self, image):
                calls.append('predict')
                return 1, 3
        obj = object.__new__(cls)
        obj.model, obj.storage_path = 'model', None
        obj.classifier = Native()
        obj.kpu = SimpleNamespace(deinit=lambda _: None)
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj._show_message = messages.append
        obj.threshold = 6
        obj.flag_add_class = obj.flag_add_sample = obj.flag_train = 0
        obj.trained = False
        self.assertEqual(obj.predict(), (None, None))
        self.assertEqual(calls, [])
        self.assertIn('请先录入训练', messages)
        obj.train()
        self.assertTrue(obj.trained)
        self.assertEqual(obj.predict(), (1, 3))
        obj.start_new_training()
        self.assertFalse(obj.trained)
        self.assertEqual(obj.predict(), (None, None))
        self.assertEqual(calls, ['train', 'predict'])
        obj.__del__()

    def test_prediction_uses_fixed_distance_boundary(self):
        cls = classifier_class(set())
        obj = object.__new__(cls)
        obj.model, obj.storage_path = 'model', None
        obj.trained, obj.threshold = True, 100
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj._show_message = lambda text: None
        obj.kpu = SimpleNamespace(deinit=lambda model: None)
        for distance, expected in ((5.9, (1, 5.9)), (6, (1, 6)), (6.1, (None, None))):
            obj.classifier = SimpleNamespace(predict=lambda image, d=distance: (1, d))
            self.assertEqual(obj.predict(), expected)
        obj.__del__()

    def test_training_saves_selected_workspace_and_releases_resources(self):
        cls = classifier_class(set())
        events = []
        class Native:
            def train(self): events.append('train')
            def save(self, name): events.append(('save', name))
            def __del__(self): events.append('classifier release')
        obj = object.__new__(cls)
        obj.classifier, obj.model = Native(), 'model'
        obj.storage_path = '/flash/xcard_slc_offline.classifier'
        obj.flag_train = 1
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj.lcd = SimpleNamespace(display=lambda img: None)
        obj.kpu = SimpleNamespace(deinit=lambda model: events.append(('deinit', model)))
        obj._save_workspace_classifier = lambda name: obj.classifier.save(name)
        obj.train()
        self.assertEqual(events[:2], ['train', ('save', obj.storage_path)])
        self.assertEqual(obj.flag_train, 0)
        obj.__del__()
        obj.__del__()
        self.assertEqual(events[2:], ['classifier release', ('deinit', 'model')])

    def test_existing_save_and_load_commands_stay_in_selected_workspace(self):
        camera, _ = load_camera('labplus_owl_xcard')
        camera.slc = SimpleNamespace(storage_path='/flash/xcard_slc_offline.classifier')
        for action in (4, 5):
            name = b'/flash/xcard_slc_creative.classifier'
            command = [0xaa, 0xbb, 2, 6, action, 0, 0, 0, len(name)] + list(name) + [0]
            camera.process_cmd(command)
        self.assertEqual(camera.k210.slc_mode_name, camera.slc.storage_path)
        self.assertEqual(camera.k210.slc_lode_mode_name, camera.slc.storage_path)

    def test_legacy_paths_cannot_access_any_reserved_workspace_file(self):
        camera, _ = load_camera('labplus_owl_xcard')
        camera.slc = SimpleNamespace(storage_path=None)
        for action in (4, 5):
            for name in ('xcard_face_offline.txt', '/flash/./xcard_color_creative.txt',
                         '/flash/xcard_color_creative.txt.bak', 'xcard_color_creative.txt.new',
                         '/flash/xcard_face_creative.txt.bak', 'xcard_face_creative.txt.new',
                         '/flash/xcard_face_builtin.txt', 'xcard_face_builtin.txt',
                         '/flash/../flash/xcard_slc_creative.classifier',
                         '/flash/xcard_slc_offline.classifier.0',
                         '/flash/xcard_slc_offline.classifier.1.meta',
                         '/flash/./xcard_slc_creative.classifier.1',
                         'xcard_slc_creative.classifier.0.meta',
                         '/flash/xcard_slc_offline.classifier.15.meta',
                         '/flash/xcard_slc_creative.classifier.2',
                         '/flash/xcard_slc_creative.classifier\x00suffix',
                         '/flash/xcard_slc_offline.classifier\x00suffix'):
                content = name.encode('utf-8')
                command = [0xaa, 0xbb, 2, 6, action, 0, 0, 0, len(content)] + list(content) + [0]
                with self.subTest(action=action, path=name):
                    with self.assertRaises(ValueError):
                        camera.process_cmd(command)

    def test_retraining_selected_workspace_starts_fresh_and_keeps_saved_file(self):
        cls = classifier_class(set())
        events = []
        class Native:
            def __del__(self): events.append('release old')
        obj = object.__new__(cls)
        obj.classifier = Native()
        obj.model = 'model'
        obj.storage_path = '/flash/xcard_slc_offline.classifier'
        obj.flag_add_class = obj.flag_add_sample = obj.flag_train = 0
        obj.requested_class_num, obj.requested_sample_num = 2, 38
        obj.class_num, obj.sample_num = 2, 18
        obj.kpu = SimpleNamespace(classifier=lambda model, count, samples:
                                  events.append((model, count, samples)) or object(),
                                  deinit=lambda model: None)
        obj.start_new_training()
        self.assertEqual(events, ['release old', ('model', 2, 38)])
        self.assertEqual(obj.flag_add_class, 1)
        with self.assertRaises(RuntimeError):
            obj.start_new_training()
        obj.__del__()

    def test_load_uses_selected_file_and_releases_previous_classifier(self):
        name = '/flash/xcard_slc_creative.classifier'
        cls = classifier_class({'xcard_slc_creative.classifier'})
        events = []
        obj = object.__new__(cls)
        class Native:
            def __del__(self): events.append('release')
        obj.classifier = Native()
        obj.model, obj.storage_path = 'model', name
        obj.requested_class_num, obj.requested_sample_num = 2, 20
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj.lcd = SimpleNamespace(display=lambda img: None)
        loaded = SimpleNamespace(__del__=lambda: events.append('loaded release'))
        factory = SimpleNamespace(load=lambda model, path: (loaded, 2, 18))
        obj.kpu = SimpleNamespace(classifier=factory, deinit=lambda model: None)
        self.assertTrue(obj.load_classifier(name))
        self.assertEqual(events, ['release'])
        self.assertIs(obj.classifier, loaded)
        self.assertFalse(obj._classifier_exists('/flash/xcard_slc_offline.classifier'))
        obj.__del__()

    def test_save_failure_is_not_reported_as_success(self):
        cls = classifier_class(set())
        obj = object.__new__(cls)
        def fail_save(path):
            raise OSError('flash full')
        obj.classifier = SimpleNamespace(train=lambda: None, save=fail_save)
        obj._save_workspace_classifier = lambda name: obj.classifier.save(name)
        obj.storage_path = '/flash/xcard_slc_offline.classifier'
        obj.flag_train = 1
        with self.assertRaisesRegex(OSError, 'flash full'):
            obj.train()
        self.assertEqual(obj.flag_train, 0)
        obj.classifier = None


if __name__ == '__main__':
    unittest.main()

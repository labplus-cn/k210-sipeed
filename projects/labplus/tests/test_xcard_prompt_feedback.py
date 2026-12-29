"""Check the XCard camera screen text without changing protocol results."""
import ast
import importlib.util
from pathlib import Path
import struct
import sys
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / 'builtin_py/labplus_owl_xcard'


def load_class(filename, name, env):
    path = SOURCE / filename
    tree = ast.parse(path.read_text(encoding='utf-8'))
    nodes = [n for n in tree.body if isinstance(n, ast.Assign)]
    nodes += [next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), env)
    return env[name]


class PromptTests(unittest.TestCase):
    def test_face_user_and_builtin_text(self):
        messages = []
        env = {'gc': SimpleNamespace(collect=lambda: None),
               'Draw_Prompt_Line': lambda text, *a: messages.append(text),
               'image': SimpleNamespace(get_affine_transform=lambda *a: None,
                                        warp_affine_ai=lambda *a: None)}
        cls = load_class('face_recognization.py', 'Face_recognization', env)
        face = SimpleNamespace(rect=lambda: (), x=lambda: 0, y=lambda: 0, w=lambda: 1, h=lambda: 1)
        frame = SimpleNamespace(draw_rectangle=lambda *a: None, draw_circle=lambda *a: None,
                                cut=lambda *a: SimpleNamespace(resize=lambda *a: SimpleNamespace(pix_to_ai=lambda: None)))
        obj = object.__new__(cls)
        obj.sensor = SimpleNamespace(snapshot=lambda: frame)
        obj.lcd = SimpleNamespace(display=lambda _: None)
        obj.img_face = SimpleNamespace(ai_to_pix=lambda: None)
        obj.dst_point = []
        obj.task_fd, obj.task_ld, obj.task_fe = 1, 2, 3
        obj.accuracy = 80
        obj.record_ftrs, obj.builtin_ftrs = ['a'], ['a', 'b']
        state = {'faces': [face], 'feature': 'a'}
        obj.kpu = SimpleNamespace(run_yolo2=lambda *a: state['faces'], forward=lambda *a: [0] * 10,
            face_encode=lambda _: state['feature'], face_compare=lambda a, b: 94 if a == b else 30,
            deinit=lambda _: None)
        for source, feature, faces, expected in (
                (0, 'a', [face], 'ID:0 :94'), (0, 'z', [face], 'X :30'),
                (0, 'a', [], '检测中...'), (1, 'a', [face], '赵华 :94'),
                (1, 'b', [face], '周丽 :94'), (1, 'z', [face], '检测中'), (1, 'a', [], '检测中')):
            obj.face_source, state['feature'], state['faces'] = source, feature, faces
            obj.clock = SimpleNamespace(tick=lambda: None)
            obj.face_recognize()
            self.assertEqual(messages[-1], expected)
        obj.__del__()

    def test_color_builtin_and_user_text(self):
        messages, selected = [], [None]
        env = {'Draw_Prompt_Line': lambda text, *a: messages.append(text) or 30,
               'Draw_CJK_String': lambda text, *a, **kw: messages.append(text),
               'PROMPT_TEXT_COLOR': (255, 204, 0), 'gc': SimpleNamespace(collect=lambda: None)}
        cls = load_class('color.py', 'Color', env)
        blob = SimpleNamespace(pixels=lambda: 3000)
        roi = SimpleNamespace(find_blobs=lambda _: [blob] if selected[0] is not None else [])
        frame = SimpleNamespace(draw_rectangle=lambda *a: None, copy=lambda **kw: roi)
        obj = object.__new__(cls)
        obj.sensor = SimpleNamespace(snapshot=lambda: frame)
        obj.lcd = SimpleNamespace(display=lambda _: None)
        obj.roi, obj.threshold_margin = [], (0, 0, 0)
        obj.threshold_list = [(0, 10, 0, 10, 0, 10)] * 2
        obj.read_only = True
        for index, expected in ((None, '检测中'), (0, '蓝色')):
            selected[0] = index
            obj.recognize()
            self.assertEqual(messages[-1], expected)
        obj.threshold_list = [(0, 10, 0, 10, 0, 10)]
        # Exercise the second built-in index by matching only the second threshold.
        roi.find_blobs = lambda _: [blob] if _[0][0] == 20 else []
        obj.threshold_list = [(0, 10, 0, 10, 0, 10), (20, 30, 0, 10, 0, 10)]
        self.assertEqual(obj.recognize(), 1)
        self.assertEqual(messages[-1], '绿色')
        obj.read_only = False
        self.assertEqual(obj.recognize(), 1)
        self.assertEqual(messages[-1], 'ID：1')

    def test_fruit_placeholder_and_future_labels(self):
        messages = []
        env = {'Draw_Prompt_Line': lambda text, *a: messages.append(text)}
        cls = load_class('kpu_kmodel.py', 'KPU_KMODEL', env)
        obj = object.__new__(cls)
        obj.task = 1
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj.lcd = SimpleNamespace(display=lambda *a, **kw: None)
        values = [[0.9, 0.1]]
        obj.kpu = SimpleNamespace(forward=lambda *a: values[0], deinit=lambda _: None)
        self.assertEqual(obj.recognize(), (0, 90))
        self.assertEqual(messages[-1], '检测中')
        env['FRUIT_MODEL_IS_PLACEHOLDER'] = False
        self.assertEqual(obj.recognize(), (0, 90))
        self.assertEqual(messages[-1], '识别到好果蔬')
        values[0] = [0.1, 0.9]
        self.assertEqual(obj.recognize(), (1, 90))
        self.assertEqual(messages[-1], '识别到坏果蔬')
        values[0] = [0.4, 0.3]
        self.assertEqual(obj.recognize(), (None, None))
        self.assertEqual(messages[-1], '检测中')
        obj.__del__()

    def test_digit_waits_without_showing_intermediate_labels(self):
        messages = []
        env = {}
        cls = load_class('cnn_mnist.py', 'CNN_MNIST', env)
        env.update(Draw_CJK_String=lambda text, *a, **kw: messages.append(text),
                   PROMPT_TEXT_COLOR=(255, 204, 0),
                   gc=SimpleNamespace(collect=lambda: None))
        frame = SimpleNamespace(draw_rectangle=lambda *a, **kw: None)
        contrast = [20]
        gray = SimpleNamespace(get_histogram=lambda: SimpleNamespace(
            get_percentile=lambda p: SimpleNamespace(value=lambda: contrast[0] if p > .5 else 0)))
        roi = SimpleNamespace(to_grayscale=lambda: gray)
        frame.copy = lambda **kw: roi
        obj = object.__new__(cls)
        obj.sensor = SimpleNamespace(snapshot=lambda: frame)
        obj.lcd = SimpleNamespace(display=lambda _: None)
        obj.task = None
        obj.candidate, obj.confirm_count = None, 0
        scores = [[0.1] * 10]
        obj._scores = lambda _: scores[0]
        contrast[0] = 0
        self.assertEqual(obj.recognize(), (None, 0))
        self.assertEqual(messages[-1], '检测中')
        contrast[0] = 200
        self.assertEqual(obj.recognize(), (None, 0))
        self.assertEqual(messages[-1], '检测中')
        scores[0] = [0, 1] + [0] * 8
        for _ in range(cls.CONFIRM_FRAMES - 1):
            self.assertEqual(obj.recognize(), (None, 0))
            self.assertEqual(messages[-1], '检测中')
        self.assertEqual(obj.recognize(), (1, 100))
        self.assertEqual(messages[-1], '识别数字：1（100.0%）')

    def test_font_contains_feedback_characters(self):
        font = (PROJECT / 'k210_model/0xa50000_Noto_Sans_CJK_SC_Light16.bin').read_bytes()
        flash = ModuleType('flash')
        def read(address, buffer):
            start = address - 0xa50000
            buffer[:] = font[start:start + len(buffer)]
        flash.read = read
        spec = importlib.util.spec_from_file_location('feedback_display', SOURCE / 'display.py')
        display = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'flash': flash, 'ustruct': struct}):
            spec.loader.exec_module(display)
        for char in '赵华周丽蓝色绿色检测中识别到好果蔬坏':
            self.assertIsNotNone(display.font_noto_sans.GetCharacterData(char), char)


if __name__ == '__main__':
    unittest.main()

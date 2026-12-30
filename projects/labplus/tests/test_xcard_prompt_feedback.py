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
                (0, 'a', [face], '已标注，ID:0 相似度：94.0%'), (0, 'z', [face], '未标注 相似度：30.0%'),
                (0, 'a', [], '检测中'), (1, 'a', [face], '已标注，赵华 相似度：94.0%'),
                (1, 'b', [face], '已标注，周丽 相似度：94.0%'), (1, 'z', [face], '未标注 相似度：30.0%'), (1, 'a', [], '检测中')):
            obj.face_source, state['feature'], state['faces'] = source, feature, faces
            obj.clock = SimpleNamespace(tick=lambda: None)
            obj.face_recognize()
            self.assertEqual(messages[-1], expected)
        obj.face_source, state['feature'], state['faces'] = 0, 'a', [face]
        obj.kpu.face_compare = lambda a, b: 94.56
        self.assertEqual(obj.face_recognize(), (2, 0, 94))
        self.assertEqual(messages[-1], '已标注，ID:0 相似度：94.0%')
        for score, expected, transmitted in ((-5.0, '未标注 相似度：0.0%', 0),
                                             (0.0, '未标注 相似度：0.0%', 0),
                                             (100.0, '已标注，ID:0 相似度：100.0%', 100),
                                             (105.0, '已标注，ID:0 相似度：100.0%', 100)):
            obj.kpu.face_compare = lambda a, b, score=score: score
            result = obj.face_recognize()
            self.assertEqual(result[2], transmitted)
            self.assertEqual(messages[-1], expected)
        obj.kpu.face_compare = lambda a, b: 94.56
        seen = []
        def confirm(status, face_id, score, source=None):
            seen.append((status, face_id, score, source))
            return (status, face_id, score) if len(seen) == 3 else None
        for _ in range(2):
            self.assertIsNone(obj.face_recognize(confirm))
            self.assertEqual(messages[-1], '检测中')
        self.assertEqual(obj.face_recognize(confirm), (2, 0, 94))
        self.assertEqual(messages[-1], '已标注，ID:0 相似度：94.0%')
        self.assertEqual(seen, [(2, 0, 94, 0)] * 3)
        # Serialize the exact score shown on the camera and decode it through
        # both host drivers, using the real three-frame confirmation callback.
        from test_mode_initialization import load_camera
        from test_mode_protocol_end_to_end import pair
        from test_xcard_face_interface import DRIVER, load_module
        camera, camera_env = load_camera('labplus_owl_xcard')
        camera_env['FACE_RESULT_REGISTERED'] = 2
        for _ in range(2):
            self.assertIsNone(obj.face_recognize(camera._stable_face_result))
            self.assertEqual(messages[-1], '检测中')
        status, face_id, score = obj.face_recognize(camera._stable_face_result)
        camera.AI_Uart_CMD(1, 5, 3, [status, face_id, score, 0])
        packet = camera.responses[-1]
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('score_xcard_driver', DRIVER / 'ai_camera.py')
        host = object.__new__(driver.AICamera)
        host.mode = driver.FACE_RECOGNIZE
        xcard_score = host._decode_result(packet)['score']
        esp_host, _, _, _, _ = pair('labplus_owl_xcard')
        path = (PROJECT.parents[2] / 'labplus_mpython_esp32s3/port/file_system/'
                'labplus_Ledong_v2/xcard_camera.py')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'XCardCamera')
        base = SimpleNamespace(SmartCamera=type(esp_host), Pin=SimpleNamespace(P15=15, P16=16))
        host_env = {'_base': base, 'ONLINE': 2, 'FACE_NO_FACE': 0,
                    'FACE_UNREGISTERED': 1, 'FACE_REGISTERED': 2,
                    'FACE_DATA_USER': 0, 'FACE_DATA_BUILTIN': 1}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), host_env)
        esp_host.__class__ = host_env['XCardCamera']
        esp_host.mode = 5
        esp_host.fcr = SimpleNamespace(status=None, id=None, max_score=None, lock=False)
        esp_host._apply_uart_packet(packet)
        self.assertTrue(messages[-1].endswith('%.1f%%' % (xcard_score * 100)))
        self.assertTrue(messages[-1].endswith('%.1f%%' % (esp_host.fcr.max_score * 100)))

        # Exercise the real listener through changing states. The score is
        # converted for display only after the original threshold comparison.
        class StopListener(BaseException):
            pass
        camera_env.update(FACE_RESULT_NO_FACE=0, FACE_RESULT_UNREGISTERED=1)
        camera.k210.mode = 5
        camera.k210.flag_fac_recognize = 1
        camera.k210.face_candidate = None
        camera.k210.face_candidate_count = 0
        camera.k210.face_candidate_source = None
        camera.fac = obj
        obj.flag_add = 0
        for feature, visible, raw_score, expected_status, expected_id, expected_score in (
                ('a', True, 80.1, 2, 0, .80),
                ('a', True, 80.0, 1, None, .80),
                ('a', False, 94.0, 0, None, None),
                ('b', True, 94.7, 2, 1, .94)):
            state['feature'], state['faces'] = feature, [face] if visible else []
            obj.record_ftrs = ['a', 'b']
            obj.kpu.face_compare = lambda a, b, raw_score=raw_score: raw_score if a == b else 30
            camera.responses.clear()
            calls = [0]
            def step():
                calls[0] += 1
                if calls[0] > 3:
                    raise StopListener()
                self.assertEqual(len(camera.responses), 0)
            camera.uart_handle = step
            with self.assertRaises(StopListener):
                camera.uart_listen()
            self.assertEqual(len(camera.responses), 1)
            packet = camera.responses[0]
            decoded = host._decode_result(packet)
            esp_host._apply_uart_packet(packet)
            self.assertEqual((decoded['status'], decoded['id'], decoded['score']),
                             (expected_status, expected_id, expected_score))
            self.assertEqual((esp_host.fcr.status, esp_host.fcr.id, esp_host.fcr.max_score),
                             (expected_status, expected_id, expected_score))
            if expected_score is not None:
                self.assertTrue(messages[-1].endswith('%.1f%%' % (expected_score * 100)))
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
        roi.find_blobs = lambda _: []
        self.assertIsNone(obj.recognize())
        self.assertEqual(messages[-2:], ['识别中...', '未识别到'])
        roi.find_blobs = lambda _: [blob] if _[0][0] == 0 else []
        self.assertEqual(obj.recognize(), 0)
        self.assertEqual(messages[-1], 'ID：0')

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
        self.assertEqual(messages[-1], '识别数字：1 概率：100.0%')
        scores[0] = [0.002] * 10
        scores[0][1] = 0.982
        self.assertEqual(obj.recognize(), (1, 98))
        self.assertEqual(messages[-1], '识别数字：1 概率：98.0%')
        scores[0][1] = 0.987
        digit, score = obj.recognize()
        self.assertEqual((digit, score), (1, 99))
        self.assertEqual(messages[-1], '识别数字：1 概率：99.0%')
        from test_mode_initialization import load_camera
        from test_mode_protocol_end_to_end import pair
        from test_xcard_face_interface import DRIVER, load_module
        camera, _ = load_camera('labplus_owl_xcard')
        camera.AI_Uart_CMD(1, 17, 2, [digit, score])
        packet = camera.responses[-1]
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('digit_xcard_driver', DRIVER / 'ai_camera.py')
        host = object.__new__(driver.AICamera)
        host.mode = driver.CNN_MNIST
        self.assertTrue(messages[-1].endswith('%.1f%%' % (host._decode_result(packet)['score'] * 100)))
        esp_host, _, _, _, _ = pair('labplus_owl_xcard')
        path = (PROJECT.parents[2] / 'labplus_mpython_esp32s3/port/file_system/'
                'labplus_Ledong_v2/xcard_camera.py')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'XCardCamera')
        base = SimpleNamespace(SmartCamera=type(esp_host), Pin=SimpleNamespace(P15=15, P16=16))
        host_env = {'_base': base, 'ONLINE': 2, 'FACE_DATA_USER': 0}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), host_env)
        esp_host.__class__ = host_env['XCardCamera']
        esp_host.mode = 17
        esp_host.cnn_mnist = SimpleNamespace(id=None, max_score=0, lock=False)
        esp_host._apply_uart_packet(packet)
        self.assertEqual(esp_host.cnn_mnist.id, digit)
        self.assertTrue(messages[-1].endswith('%.1f%%' % (esp_host.cnn_mnist.max_score * 100)))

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
        for char in '赵华周丽蓝色绿色检测中识别到好果蔬坏未标注相似度概率：%':
            self.assertIsNotNone(display.font_noto_sans.GetCharacterData(char), char)


if __name__ == '__main__':
    unittest.main()

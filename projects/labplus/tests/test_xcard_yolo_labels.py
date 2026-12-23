"""Validate XCard YOLO labels using the bundled font and simulated images."""
import ast
import importlib.util
import random
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
FIRMWARE = PROJECT / 'builtin_py' / 'labplus_owl_xcard'
FONT = PROJECT / 'k210_model' / '0xa50000_Noto_Sans_CJK_SC_Light16.bin'
LABELS = ['飞机', '自行车', '鸟', '船', '瓶子', '公交车', '汽车', '猫', '椅子', '奶牛',
          '餐桌', '狗', '马', '摩托', '人', '盆栽', '羊', '沙发', '火车', '电视']


class Image:
    def __init__(self):
        self.pixels = []

    def width(self):
        return 320

    def height(self):
        return 240

    def draw_rectangle(self, *args, **kwargs):
        pass

    def set_pixel(self, x, y, color):
        if not (0 <= x < 320 and 0 <= y < 240):
            raise AssertionError('label pixel outside image')
        self.pixels.append((x, y))


class YoloLabelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        font_data = FONT.read_bytes()
        flash = types.ModuleType('flash')

        def read(address, buffer):
            start = address - 0xa50000
            data = font_data[start:start + len(buffer)]
            if start < 0 or len(data) != len(buffer):
                raise ValueError('invalid font address')
            buffer[:] = data

        flash.read = read
        spec = importlib.util.spec_from_file_location('xcard_test_display', FIRMWARE / 'display.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'flash': flash, 'ustruct': struct}):
            spec.loader.exec_module(module)
        cls.display = module

        source = FIRMWARE / 'yolo_detect.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        class_node = next(n for n in tree.body if isinstance(n, ast.ClassDef))
        cls.draws = []

        def draw(label, x, y, img, **kwargs):
            before = len(img.pixels)
            result = module.Draw_CJK_String(label, x, y, img, **kwargs)
            pixels = set(img.pixels[before:])
            cls.draws.append((label, result, pixels))
            return result

        clock = types.SimpleNamespace(tick=lambda: None)
        env = {'time': types.SimpleNamespace(clock=lambda: clock, sleep=lambda _: None),
               'ustruct': struct, 'font_noto_sans': module.font_noto_sans,
               'PROMPT_TEXT_COLOR': module.PROMPT_TEXT_COLOR, 'Draw_CJK_String': draw}
        exec(compile(ast.Module(body=[class_node], type_ignores=[]), str(source), 'exec'), env)
        cls.yolo_class = env['YOLO_DETECT']

    def setUp(self):
        self.draws.clear()
        self.img = Image()
        self.objects = []
        sensor = types.SimpleNamespace(snapshot=lambda: self.img, reset=lambda **kw: None,
            set_pixformat=lambda _: None, set_framesize=lambda _: None,
            set_windowing=lambda _: None, skip_frames=lambda _: None, run=lambda _: None,
            RGB565=1, QVGA=1)
        kpu = types.SimpleNamespace(memtest=lambda: None, load=lambda _: 1,
            init_yolo2=lambda *a: None, run_yolo2=lambda *a: self.objects, deinit=lambda _: None)
        lcd = types.SimpleNamespace(display=lambda _: None)
        self.camera = self.yolo_class(sensor, kpu, lcd)

    def test_all_labels_match_font_and_class_order(self):
        self.assertEqual(self.camera.classes, LABELS)
        for index, label in enumerate(LABELS):
            for char in label:
                self.assertIsNotNone(self.display.font_noto_sans.GetCharacterData(char))
            img = Image()
            width = self.camera.label_widths[index]
            _, (_, last_y) = self.display.Draw_CJK_String(
                label, 320 - width, 208, img, color=self.display.PROMPT_TEXT_COLOR, scale=2)
            self.assertEqual(last_y, 208)
            self.assertTrue(img.pixels)

    def test_multiple_targets_avoid_overlap_and_preserve_result(self):
        rng = random.Random(1234)
        for _ in range(40):
            self.draws.clear()
            self.img = Image()
            self.objects[:] = [types.SimpleNamespace(
                x=lambda x=x: x, y=lambda y=y: y, classid=lambda i=i: i,
                rect=lambda x=x, y=y: (x, y, 10, 10), value=lambda: 0.9,
                objnum=lambda: 12)
                for i, x, y in [(rng.randrange(20), rng.randrange(320), rng.randrange(240))
                                for _ in range(12)]]
            first = self.objects[0].classid()
            self.assertEqual(self.camera.recognize(), (first, 90, 12))
            used = set()
            for label, (_, (_, last_y)), pixels in self.draws:
                self.assertIn(label, LABELS)
                self.assertTrue(pixels)
                self.assertLessEqual(last_y + 32, 240)
                self.assertFalse(used.intersection(pixels))
                used.update(pixels)


if __name__ == '__main__':
    unittest.main()

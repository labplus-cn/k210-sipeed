"""Check outlined text against the original glyph raster and screen bounds."""
import importlib.util
from pathlib import Path
import struct
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / 'builtin_py/labplus_owl_xcard/display.py'
WHITE, BLACK = (255, 255, 255), (0, 0, 0)


class Image:
    def __init__(self):
        self.pixels = {}

    def width(self): return 110
    def height(self): return 110

    def set_pixel(self, x, y, color):
        if not (0 <= x < self.width() and 0 <= y < self.height()):
            raise AssertionError('pixel outside image')
        self.pixels[x, y] = color

    def draw_rectangle(self, rect, color, fill):
        assert fill
        x, y, w, h = rect
        for py in range(y, y + h):
            for px in range(x, x + w):
                self.set_pixel(px, py, color)


class OutlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        font = (PROJECT / 'k210_model/0xa50000_Noto_Sans_CJK_SC_Light16.bin').read_bytes()
        flash = ModuleType('flash')
        def read(address, buffer):
            start = address - 0xa50000
            buffer[:] = font[start:start + len(buffer)]
        flash.read = read
        spec = importlib.util.spec_from_file_location('outline_display', SOURCE)
        cls.display = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'flash': flash, 'ustruct': struct}):
            spec.loader.exec_module(cls.display)

    def test_white_glyphs_and_black_border_with_wrap(self):
        for radius in (1, 2):
            with self.subTest(radius=radius):
                plain, outlined = Image(), Image()
                args = ('检测中 A9', 25, 3)
                layout = self.display.Draw_CJK_String(*args, plain, color=WHITE, max_width=75)
                result = self.display.Draw_CJK_String(*args, outlined, color=WHITE, max_width=75,
                                                      outline_width=radius)
                self.assertEqual(layout, result)
                white = {p for p, c in outlined.pixels.items() if c == WHITE}
                self.assertEqual(white, set(plain.pixels))
                self.assertGreater(len({p for p, c in outlined.pixels.items() if c == BLACK}), 0)
                expected = {(x + dx, y + dy) for x, y in white
                            for dx in range(-radius, radius + 1) for dy in range(-radius, radius + 1)
                            if 0 <= x + dx < 100 and 0 <= y + dy < outlined.height()}
                self.assertEqual(set(outlined.pixels), expected)

    def test_invalid_width(self):
        for radius in (-1, 3, 1.5, True):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                self.display.Draw_CJK_String('A', 0, 0, Image(), outline_width=radius)


if __name__ == '__main__':
    unittest.main()

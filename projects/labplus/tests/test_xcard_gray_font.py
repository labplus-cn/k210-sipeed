"""Host checks for the XCard grayscale renderer and Flash placement."""
import importlib.util
from pathlib import Path
import struct
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / 'builtin_py/labplus_owl_xcard'
FONT = PROJECT / 'font_assets/xcard_aa24_5000/xcard_aa24_5000.bin'
ADDRESS = 0xA50000


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Image:
    def __init__(self, width=160, height=100):
        self.w, self.h = width, height
        self.data = bytearray([0xFF, 0xFF] * (width * height))

    def width(self): return self.w
    def height(self): return self.h
    def to_bytes(self): return self.data


class GrayFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = FONT.read_bytes()
        flash = ModuleType('flash')

        def read(address, buf):
            start = address - ADDRESS
            if start < 0 or start + len(buf) > len(cls.binary):
                raise OSError('out of font')
            buf[:] = cls.binary[start:start + len(buf)]

        flash.read = read
        with patch.dict(sys.modules, {'flash': flash, 'ustruct': struct}):
            cls.gray_module = load('gray_font', SOURCE / 'gray_font.py')
            with patch.dict(sys.modules, {'gray_font': cls.gray_module}):
                cls.display = load('gray_display', SOURCE / 'display.py')
        # Retain the fake flash for lazy index and glyph reads.
        cls.gray_module.flash = flash

    def test_font_dispatch_and_lookup(self):
        font = self.display._gray_font
        self.assertIsNotNone(font)
        for char in '切换模式中赵华0A%':
            advance, data = font.glyph(char)
            self.assertTrue(1 <= advance <= 24)
            self.assertEqual(len(data), 288)
        self.assertEqual(font.glyph('\U0001f642'), font.glyph('?'))

    def test_24px_default_and_larger_font_compatibility(self):
        self.assertEqual((self.display._gray_font.width, self.display._gray_font.height), (24, 24))
        self.assertEqual(self.display._gray_font.glyph_bytes, 288)
        for size in (26, 30, 32):
            with self.subTest(size=size):
                older_path = ('font_assets/xcard_aa26_5000/xcard_aa26_5000.bin' if size == 26 else ('font_assets/xcard_aa%d/xcard_aa%d.bin' % (size, size)))
                older = (PROJECT / older_path).read_bytes()
                flash = ModuleType('old_flash')
                def read(address, buf):
                    start = address - ADDRESS
                    buf[:] = older[start:start + len(buf)]
                flash.read = read
                with patch.object(self.gray_module, 'flash', flash):
                    font = self.gray_module.GrayFont.open(ADDRESS)
                    self.assertEqual((font.width, font.height, font.glyph_bytes),
                                     (size, size, size * size // 2))
                    self.assertEqual(len(font.glyph('中')[1]), size * size // 2)
                    image = Image()
                    font.draw('中文', 0, 0, image, (255, 255, 255), 1, None, 1)
                    self.assertNotEqual(image.data, bytearray([255, 255] * (image.w * image.h)))

    def test_large_font_index_and_flash_boundary(self):
        font = self.display._gray_font
        self.assertGreater(font.count, 4096)
        font.glyph("中")
        self.assertEqual(len(font.index), font.count * 4)
        # Last indexed character must be read from its own bitmap.
        code, = struct.unpack_from('<H', self.binary, 16 + (font.count - 1) * 4)
        self.assertTrue(any(font.glyph(chr(code))[1]))
        self.assertLessEqual(ADDRESS + len(self.binary), 0xC50000)
        damaged = bytearray(self.binary[:16])
        struct.pack_into('<H', damaged, 8, 65535)
        struct.pack_into('<I', damaged, 12, 16 + 65535 * 4)
        with patch.object(self.gray_module.flash, 'read',
                          side_effect=lambda address, buf: buf.__setitem__(slice(None), damaged)):
            with self.assertRaisesRegex(ValueError, 'invalid XGF1 index'):
                self.gray_module.GrayFont.open(ADDRESS)

    def test_index_read_failure_can_retry(self):
        font = self.gray_module.GrayFont.open(ADDRESS)
        read = self.gray_module.flash.read
        with patch.object(self.gray_module.flash, 'read', side_effect=OSError('read failed')):
            with self.assertRaises(OSError):
                font.glyph('概')
        self.assertIsNone(font.index)
        with patch.object(self.gray_module.flash, 'read', side_effect=read):
            self.assertEqual(len(font.glyph('概')[1]), 288)

    def test_text_mask_matches_glyphs_and_outline(self):
        # Build the expected mask independently from the packed glyphs.
        count, = struct.unpack_from('<H', self.binary, 8)
        offset, = struct.unpack_from('<I', self.binary, 12)
        entries = {}
        for i in range(count):
            cp, advance, _ = struct.unpack_from('<HBB', self.binary, 16 + 4 * i)
            entries[chr(cp)] = (advance, i)
        text = '识别数字：5 概率：100.0%'
        width, height = 640, 80
        font = self.display._gray_font
        for scale, radius in ((1, 0), (1, 1), (1, 2), (2, 1)):
            with self.subTest(scale=scale, radius=radius):
                foreground = bytearray(width * height)
                x = 4
                for char in text:
                    advance, index = entries[char]
                    glyph = self.binary[offset + index * 288:offset + (index + 1) * 288]
                    for row in range(24):
                        for col in range(24):
                            packed = glyph[row * 12 + col // 2]
                            alpha = packed & 15 if col % 2 else packed >> 4
                            for dy in range(scale):
                                for dx in range(scale):
                                    px = x + col * scale + dx
                                    py = 3 + row * scale + dy
                                    if 0 <= px < width and 0 <= py < height:
                                        pos = py * width + px
                                        foreground[pos] = max(foreground[pos], alpha)
                    x += advance * scale
                outline = bytearray(width * height)
                if radius:
                    for pos, alpha in enumerate(foreground):
                        if not alpha:
                            continue
                        y, x = divmod(pos, width)
                        for yy in range(max(0, y - radius), min(height, y + radius + 1)):
                            for xx in range(max(0, x - radius), min(width, x + radius + 1)):
                                dst = yy * width + xx
                                outline[dst] = max(outline[dst], alpha)
                expected = bytes((fg << 4) | edge for fg, edge in zip(foreground, outline))
                mask, left, top, w, h, _ = font._layout(text, 4, 3, width, height, scale, None, radius)
                actual = bytearray(width * height)
                for row in range(h):
                    start = (top + row) * width + left
                    actual[start:start + w] = mask[row * w:(row + 1) * w]
                self.assertEqual(bytes(actual), expected)

    def test_blend_endpoints_and_color_channels(self):
        blend = self.gray_module._blend_pixel
        table = self.gray_module._blend_table((255, 0, 0))
        red = (31 << 3)
        for pixel in (0, 0xffff, 0x1234, 0x8a51):
            self.assertEqual(blend(pixel, 0, table), pixel)
            self.assertEqual(blend(pixel, 15, table), red)
        mid = blend(0, 8, table)
        self.assertGreater((mid >> 3) & 31, 0)
        self.assertEqual(mid & 0xff07, 0)

    def test_render_wrap_outline_and_cache(self):
        img = Image()
        result = self.display.Draw_CJK_String('检测中 A9', 2, 2, img,
                                              max_width=95, outline_width=1)
        self.assertGreater(result[1][1], 2)
        self.assertTrue(any(v not in (0, 255) for v in img.data))
        self.assertNotEqual(img.data, bytearray([255, 255] * (img.w * img.h)))
        self.assertEqual(img.data[-2:], b'\xff\xff')
        before = len(self.display._gray_font.cache)
        self.display.Draw_CJK_String('检测中 A9', 2, 2, Image(),
                                     max_width=95, outline_width=1)
        self.assertEqual(len(self.display._gray_font.cache), before)
        self.assertLessEqual(before, 2)

    def test_rgb565_required_and_scale_checked(self):
        img = Image()
        img.data = bytearray(img.w * img.h)
        with self.assertRaisesRegex(ValueError, 'RGB565'):
            self.display.Draw_CJK_String('A', 0, 0, img)
        for scale in (0, 4, True, 1.5):
            with self.assertRaises(ValueError):
                self.display.Draw_CJK_String('A', 0, 0, Image(), scale=scale)

    def test_pack_region_and_checksum(self):
        pack = load('gray_font_pack', PROJECT / 'pack_firmware.py')
        import tempfile
        pack.validate_xcard_gray_font(self.binary)
        damaged = bytearray(self.binary)
        damaged[-1] ^= 1
        with self.assertRaisesRegex(ValueError, 'checksum'):
            pack.validate_xcard_gray_font(damaged)
        source = PROJECT / 'k210_model/labplus_owl_2024_models_0x300000.bin'
        with tempfile.TemporaryDirectory() as tmp:
            result = pack.prepare_xcard_models(source, Path(tmp) / 'models.bin')
            with result.open('rb') as f:
                f.seek(pack.XCARD_FONT_ADDR - pack.MODEL_ADDR)
                self.assertEqual(f.read(len(self.binary)), self.binary)
                f.seek(pack.XCARD_TARGET_MODEL_ADDR - pack.MODEL_ADDR)
                target = pack.XCARD_TARGET_RESOURCE.read_bytes()
                self.assertEqual(f.read(len(target)), target)
            pack.validate_xcard_digit_model(result)


if __name__ == '__main__':
    unittest.main()

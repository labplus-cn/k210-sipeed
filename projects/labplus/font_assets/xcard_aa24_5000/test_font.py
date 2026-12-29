"""Validate the XGF1 resource and current XCard display strings."""
import ast
import hashlib
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parents[1] / "builtin_py" / "labplus_owl_xcard"
HEADER = struct.Struct("<4sBBBBHHI")
ENTRY = struct.Struct("<HBB")
GLYPH_BYTES = 288


class FontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = (ROOT / "xcard_aa24_5000.bin").read_bytes()
        cls.header = HEADER.unpack_from(cls.data)
        cls.count = cls.header[5]
        cls.entries = [ENTRY.unpack_from(cls.data, HEADER.size + i * ENTRY.size)
                       for i in range(cls.count)]
        cls.chars = {chr(cp) for cp, _, _ in cls.entries}

    def test_structure(self):
        magic, width, height, bpp, flags, count, entry_size, offset = self.header
        self.assertEqual((magic, width, height, bpp, flags, entry_size),
                         (b"XGF1", 24, 24, 4, 0, 4))
        self.assertEqual(offset, HEADER.size + count * ENTRY.size)
        self.assertEqual(len(self.data), offset + count * GLYPH_BYTES)
        self.assertEqual([e[0] for e in self.entries], sorted(set(e[0] for e in self.entries)))
        self.assertTrue(all(1 <= adv <= 24 and reserved == 0 for _, adv, reserved in self.entries))
        self.assertTrue(set(chr(i) for i in range(32, 127)) <= self.chars)

    def test_bitmap_and_checksum(self):
        offset = self.header[7]
        levels = set()
        for i, (cp, _, _) in enumerate(self.entries):
            glyph = self.data[offset + i * GLYPH_BYTES:offset + (i + 1) * GLYPH_BYTES]
            if cp != 32:
                self.assertTrue(any(glyph), "empty glyph U+%04X" % cp)
            for b in glyph:
                levels.update((b >> 4, b & 15))
        self.assertTrue(set(range(1, 15)) <= levels)
        info = json.loads((ROOT / "build.json").read_text(encoding="utf-8"))
        self.assertEqual(info["sha256"], hashlib.sha256(self.data).hexdigest())
        self.assertEqual(info["bytes"], len(self.data))

    def test_common_han(self):
        source = "".join((ROOT / "common_5000.txt").read_text(encoding="utf-8-sig").split())
        previous = (ROOT / "common_2500.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(len(set(source)), 4845)
        self.assertEqual(len(source), 4845)
        self.assertEqual(len(set(previous)), 2500)
        self.assertTrue(set(source + previous) <= self.chars)
        info = json.loads((ROOT / "build.json").read_text(encoding="utf-8"))
        self.assertEqual(info["linked_character_count"], len(source))
        self.assertEqual(info["common_han_count"], len(set(source + previous)))
    def test_tall_symbol_fits_cell(self):
        index = next(i for i, (cp, _, _) in enumerate(self.entries) if cp == ord("|"))
        offset = self.header[7] + index * GLYPH_BYTES
        glyph = self.data[offset:offset + GLYPH_BYTES]
        # Only a faint resampling fringe may reach the first or last row.
        self.assertLessEqual(max(glyph[:12] + glyph[-12:]), 0x11)

    def test_display_strings(self):
        names = ("_boot.py", "cnn_mnist.py", "color.py", "face_recognization.py",
                 "self_learning_classifier.py", "kpu_kmodel.py", "labplus.py")
        constants = {"BUILTIN_COLOR_NAMES", "BUILTIN_FACE_NAMES", "FRUIT_CLASS_LABELS",
                     "label", "status_text"}
        calls = {"Draw_CJK_String": 0, "Draw_Prompt_Line": 0,
                 "_show_message": 0, "show_text_screen": 1}
        missing = set()
        for name in names:
            tree = ast.parse((SOURCE / name).read_text(encoding="utf-8-sig"))
            nodes = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    key = fn.id if isinstance(fn, ast.Name) else (
                        fn.attr if isinstance(fn, ast.Attribute) else "")
                    if key in calls and len(node.args) > calls[key]:
                        nodes.append(node.args[calls[key]])
                if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id in constants for t in node.targets
                ):
                    nodes.append(node.value)
            for node in nodes:
                for part in ast.walk(node):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        missing.update(c for c in part.value if ord(c) > 127 and c not in self.chars)
        self.assertFalse(missing, "Missing display characters: " + "".join(sorted(missing)))


if __name__ == "__main__":
    unittest.main()

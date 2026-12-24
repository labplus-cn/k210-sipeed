"""Check the XCard-only boot-frame filesystem packaging path."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('xcard_boot_pack_test', PROJECT / 'pack_firmware.py')
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class BootFilesystemPackagingTests(unittest.TestCase):
    def test_face_database_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'faces.txt'
            path.write_text("bytearray(b'abc')\nbytearray(b'def')\n", encoding='utf-8')
            self.assertEqual(pack.validate_xcard_face_database(path), (2, 3))
            path.write_text("\ufeff  bytearray(b'abc')  \n\n b'def'\n", encoding='utf-8')
            self.assertEqual(pack.read_xcard_face_database(path), [b'abc', b'def'])
            for invalid in ("bytearray(b'abc')\nbytearray(b'd')\n", "print('x')\n", ''):
                path.write_text(invalid, encoding='utf-8')
                with self.assertRaises(ValueError):
                    pack.validate_xcard_face_database(path)

    def test_default_xcard_stages_frames_without_changing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            source.mkdir()
            (source / 'gansu.jpg').write_bytes(b'existing')
            for name in pack.XCARD_UNUSED_FILES:
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'other boards')
            dest = root / 'staged'
            pack.stage_xcard_default_filesystem(source, dest)
            self.assertEqual((dest / 'gansu.jpg').read_bytes(), b'existing')
            for name in pack.XCARD_UNUSED_FILES:
                self.assertFalse((dest / name).exists())
                self.assertEqual((source / name).read_bytes(), b'other boards')
            for name in pack.XCARD_BOOT_FRAME_NAMES:
                self.assertEqual((dest / name).read_bytes(), (pack.XCARD_BOOT_FRAMES / name).read_bytes())
                self.assertFalse((source / name).exists())
            self.assertEqual(pack.read_xcard_face_database(dest / pack.XCARD_FACE_DATABASE.name),
                             pack.read_xcard_face_database(pack.XCARD_FACE_DATABASE))
            self.assertFalse((source / pack.XCARD_FACE_DATABASE.name).exists())

    def test_missing_or_conflicting_frame_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            source.mkdir()
            (source / 'xboot0.jpg').write_bytes(b'user data')
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                pack.stage_xcard_default_filesystem(source, root / 'out')
            self.assertEqual((source / 'xboot0.jpg').read_bytes(), b'user data')
            (source / 'xboot0.jpg').unlink()
            with patch.object(pack, 'XCARD_BOOT_FRAMES', root / 'missing'):
                with self.assertRaisesRegex(ValueError, 'missing or empty'):
                    pack.stage_xcard_default_filesystem(source, root / 'out')

    def test_pack_only_overlays_default_xcard_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'spiffs' / 'fs').mkdir(parents=True)
            (root / 'spiffs' / 'fs' / 'gansu.jpg').write_bytes(b'existing')
            (root / 'config_board_labplus_owl_xcard.mk').write_text(
                'CONFIG_SPIFFS_START_ADDR=0xF00000\nCONFIG_SPIFFS_SIZE=0x100000\n')
            firmware, models, image = (root / 'firmware.bin', root / 'models.bin', root / 'input.img')
            firmware.write_bytes(b'firmware')
            models.write_bytes(b'model')
            image.write_bytes(b'\0' * 0x100000)
            custom = root / 'custom'
            custom.mkdir()
            (custom / 'custom.txt').write_text('custom')
            observed = []
            def generate(source, output, *args):
                observed.append({p.name for p in source.iterdir()})
                output.write_bytes(b'\0' * 0x100000)
            def write(partitions, output):
                output.write_bytes(b'package')
            args = SimpleNamespace(board='owl_xcard', firmware=firmware, models=models,
                                   spiffs=None, fs_dir=None, mkspiffs=None,
                                   output=root / 'result.kfpkg', strip_xcard_songti=False)
            with patch.object(pack, 'PROJECT', root), patch.object(pack, 'validate_xcard_digit_model'), \
                 patch.object(pack, 'validate_xcard_target_model'), patch.object(pack, 'generate_spiffs', generate), \
                 patch.object(pack, 'write_kfpkg', write):
                pack.pack(args)
                self.assertEqual(observed[-1], {'gansu.jpg', pack.XCARD_FACE_DATABASE.name,
                                                *pack.XCARD_BOOT_FRAME_NAMES})
                args.fs_dir = custom
                pack.pack(args)
                self.assertEqual(observed[-1], {'custom.txt'})
                args.spiffs = image
                pack.pack(args)
                self.assertEqual(len(observed), 2)


if __name__ == '__main__':
    unittest.main()

"""Check the XCard CNN model and its Flash image without modifying it."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('labplus_pack_firmware', PROJECT / 'pack_firmware.py')
pack_firmware = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack_firmware)


class XCardDigitPackTests(unittest.TestCase):
    def test_bundled_model_is_the_112x112_cnn(self):
        data = pack_firmware.XCARD_DIGIT_RESOURCE.read_bytes()
        self.assertEqual(data[:8], b'LDMK\x04\x00\x00\x00')
        self.assertEqual(len(data), 550124)
        pack_firmware.validate_xcard_digit_resource(data)

    def test_incompatible_digit_resource_is_rejected(self):
        original = pack_firmware.XCARD_DIGIT_RESOURCE.read_bytes()
        for position in (0, 64, len(original) - 1):
            with self.subTest(position=position):
                corrupted = bytearray(original)
                corrupted[position] ^= 1
                with self.assertRaises(ValueError):
                    pack_firmware.validate_xcard_digit_resource(corrupted)
        with self.assertRaises(ValueError):
            pack_firmware.validate_xcard_digit_resource(original[:32])

    def test_default_package_keeps_digit_and_target_at_fixed_addresses(self):
        source = PROJECT / 'k210_model' / 'labplus_owl_2024_models_0x300000.bin'
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            firmware, spiffs, output = temp / 'labplus.bin', temp / 'spiffs.img', temp / 'out.kfpkg'
            firmware.write_bytes(b'firmware')
            spiffs.write_bytes(bytes(0x100000))
            args = SimpleNamespace(board='owl_xcard', firmware=firmware, models=source,
                                   spiffs=spiffs, output=output, fs_dir=None,
                                   mkspiffs=None, strip_xcard_songti=True)
            pack_firmware.pack(args)
            with ZipFile(output) as package:
                manifest = json.loads(package.read('flash-list.json'))
                models = package.read('0x300000.bin')
            entries = {item['bin']: item['address'] for item in manifest['files']}
            self.assertEqual(entries['0x300000.bin'], 0x300000)
            offset = pack_firmware.XCARD_DIGIT_MODEL_ADDR - pack_firmware.MODEL_ADDR
            digit = pack_firmware.XCARD_DIGIT_RESOURCE.read_bytes()
            self.assertEqual(models[offset:offset + len(digit)], digit)
            offset = pack_firmware.XCARD_TARGET_MODEL_ADDR - pack_firmware.MODEL_ADDR
            target = pack_firmware.XCARD_TARGET_RESOURCE.read_bytes()
            self.assertEqual(models[offset:offset + len(target)], target)
            offset = pack_firmware.XCARD_DIGIT_MODEL_ADDR - pack_firmware.MODEL_ADDR + len(digit)
            end = pack_firmware.XCARD_SONGTI_ADDR + pack_firmware.XCARD_SONGTI_SIZE - pack_firmware.MODEL_ADDR
            self.assertEqual(models[offset:end], b'\xff' * (end - offset))

    def test_modified_or_truncated_digit_model_is_rejected(self):
        source = PROJECT / 'k210_model' / 'labplus_owl_2024_models_0x300000.bin'
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            modified = temp / 'models.bin'
            shutil.copyfile(source, modified)
            offset = pack_firmware.XCARD_DIGIT_MODEL_ADDR - pack_firmware.MODEL_ADDR
            with modified.open('r+b') as image:
                image.seek(offset + 64)
                value = image.read(1)
                image.seek(offset + 64)
                image.write(bytes((value[0] ^ 1,)))
            with self.assertRaisesRegex(ValueError, '0x610000'):
                pack_firmware.validate_xcard_digit_model(modified)
            firmware, spiffs, output = temp / 'labplus.bin', temp / 'spiffs.img', temp / 'out.kfpkg'
            firmware.write_bytes(b'firmware')
            spiffs.write_bytes(bytes(0x100000))
            output.write_bytes(b'previous package')
            args = SimpleNamespace(board='owl_xcard', firmware=firmware, models=modified,
                                   spiffs=spiffs, output=output, fs_dir=None,
                                   mkspiffs=None, strip_xcard_songti=False)
            with self.assertRaisesRegex(ValueError, '0x610000'):
                pack_firmware.pack(args)
            self.assertEqual(output.read_bytes(), b'previous package')
            with modified.open('r+b') as image:
                image.truncate(offset + 10)
            with self.assertRaisesRegex(ValueError, '0x610000'):
                pack_firmware.validate_xcard_digit_model(modified)


if __name__ == '__main__':
    unittest.main()

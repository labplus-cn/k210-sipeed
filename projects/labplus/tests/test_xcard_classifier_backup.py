"""Exercise SD backup and workspace restore with temporary files."""
import binascii
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / 'examples/xcard_classifier_backup.py'


class BackupTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('backup_helper', PATH)
        self.tool = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'uhashlib': hashlib, 'ubinascii': binascii}):
            spec.loader.exec_module(self.tool)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.flash, self.sd = root / 'flash', root / 'sd'
        self.flash.mkdir()
        self.sd.mkdir()
        self.tool.FLASH_DIR, self.tool.SD_DIR = str(self.flash), str(self.sd)
        self.online = 'xcard_slc_creative.classifier'
        self.offline = 'xcard_slc_offline.classifier'
        for name, data in {self.online + '.0': b'online-old', self.online + '.0.meta': b'meta-old',
                           self.offline + '.1': b'offline-old', self.offline + '.1.meta': b'off-meta',
                           'other.txt': b'untouched'}.items():
            (self.flash / name).write_bytes(data)

    def contents(self):
        return {p.name: p.read_bytes() for p in self.flash.iterdir()}

    def test_restore_only_selected_workspace(self):
        original = self.contents()
        self.tool.backup('online', 'original')
        self.tool.backup('offline', 'original')
        (self.flash / (self.online + '.1')).write_bytes(b'new')
        (self.flash / (self.online + '.1.meta')).write_bytes(b'new-meta')
        self.assertFalse(self.tool.verify('online', 'original'))
        self.assertTrue(self.tool.verify('offline', 'original'))
        self.tool.restore('online', 'original', 'before_restore', 'RESTORE online')
        self.assertEqual(self.contents(), original)
        self.assertTrue(self.tool.verify('online', 'original'))
        self.assertTrue(self.tool.verify('offline', 'original'))
        self.assertFalse(self.tool.verify('online', 'before_restore'))
        self.tool.restore('online', 'before_restore', 'second_safety', 'RESTORE online')
        self.assertEqual((self.flash / (self.online + '.1')).read_bytes(), b'new')
        self.assertTrue(self.tool.verify('offline', 'original'))

    def test_reject_corruption_truncation_and_wrong_workspace_before_writes(self):
        directory = Path(self.tool.backup('online', 'original'))
        original = self.contents()
        manifest = directory / 'manifest.txt'
        saved = manifest.read_text()
        manifest.write_text(saved.rsplit('END ', 1)[0])
        with self.assertRaises(ValueError):
            self.tool.restore('online', 'original', 'safety', 'RESTORE online')
        manifest.write_text(saved)
        (directory / (self.online + '.0')).write_bytes(b'corrupt')
        with self.assertRaises(OSError):
            self.tool.restore('online', 'original', 'safety', 'RESTORE online')
        with self.assertRaises(ValueError):
            self.tool.restore('offline', 'original', 'safety', 'RESTORE online')
        self.assertEqual(self.contents(), original)

    def test_no_overwrite_and_unrecognized_files_fail_closed(self):
        self.tool.backup('online', 'original')
        with self.assertRaises(OSError):
            self.tool.backup('online', 'original')
        with self.assertRaises(ValueError):
            self.tool.backup('online', '../offline')
        (self.flash / (self.online + '.99')).write_bytes(b'unknown')
        with self.assertRaises(ValueError):
            self.tool.restore('online', 'original', 'safety', 'RESTORE online')

    def test_failed_safety_backup_leaves_flash_unchanged(self):
        self.tool.backup('offline', 'original')
        original = self.contents()
        with patch.object(self.tool, '_copy', side_effect=OSError('SD full')):
            with self.assertRaises(OSError):
                self.tool.restore('offline', 'original', 'safety', 'RESTORE offline')
        self.assertEqual(self.contents(), original)


if __name__ == '__main__':
    unittest.main()

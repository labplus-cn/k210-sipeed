"""Verify the on-device slot test fixture preserves non-fixture files."""
import builtins
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

PROJECT = Path(__file__).resolve().parents[1]
PATH = PROJECT / 'examples/xcard_classifier_slots_fixture.py'


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        spec = importlib.util.spec_from_file_location('slots_fixture_test', PATH)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'ubinascii': zlib}):
            spec.loader.exec_module(self.module)
        self.module.os = SimpleNamespace(stat=lambda path: self.path(path).stat(),
                                         remove=lambda path: self.path(path).unlink())
        self.module.open = lambda path, mode='r': builtins.open(self.path(path), mode)

    def path(self, path):
        assert path.startswith('/flash/')
        return self.root / path[7:]

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.root.iterdir()}

    def test_empty_workspace_prepare_and_cleanup_preserve_other(self):
        other = self.path(self.module.base('creative') + '.0')
        other.write_bytes(b'other user data')
        self.module.prepare('offline')
        self.module.prepare('offline')
        self.assertEqual(len(self.snapshot()), 17)
        self.assertEqual(other.read_bytes(), b'other user data')
        self.module.cleanup('offline')
        self.assertEqual(self.snapshot(), {other.name: b'other user data'})

    def test_existing_user_slot_blocks_setup_without_writes(self):
        old = self.path(self.module.base('offline') + '.8')
        old.write_bytes(b'user data')
        before = self.snapshot()
        with self.assertRaises(OSError):
            self.module.prepare('offline')
        self.assertEqual(self.snapshot(), before)

    def test_keep_slot_validates_model_and_never_removes_it(self):
        name = self.module.base('offline')
        data, meta = self.path(name + '.0'), self.path(name + '.0.meta')
        data.write_bytes(b'user model')
        meta.write_bytes(b'user metadata')
        class Classifier:
            @staticmethod
            def _workspace_records(inspector, path):
                return [(1, 0, path + '.0')]
        events = []
        kpu = SimpleNamespace(load=lambda address: 'model',
                              deinit=lambda model: events.append(model),
                              classifier=SimpleNamespace(load=lambda model, path: (object(), 2, 20)))
        with patch.dict(sys.modules, {'self_learning_classifier': SimpleNamespace(Self_learning_classifier=Classifier),
                                      'KPU': kpu}):
            self.module.prepare('offline', keep_slot=0)
        self.module.cleanup('offline')
        self.assertEqual(self.snapshot(), {data.name: b'user model', meta.name: b'user metadata'})
        self.assertEqual(events, ['model'])


if __name__ == '__main__':
    unittest.main()

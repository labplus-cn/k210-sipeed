"""Exercise workspace recovery with real files and simulated power loss."""
import builtins
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from test_xcard_classifier_workspaces import classifier_class


class PowerLoss(BaseException):
    pass


class WorkspaceStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fail_at = None
        self.cls = classifier_class(set())
        env = self.cls._file_checksum.__globals__
        env['ubinascii'] = zlib
        env['os'] = SimpleNamespace(stat=lambda name: self.path(name).stat(), remove=self.remove)
        env['open'] = self.open
        self.factory = Factory(self)

    def path(self, name):
        assert name.startswith('/flash/') and '/' not in name[7:]
        return self.root / name[7:]

    def checkpoint(self, label):
        if self.fail_at == label:
            raise PowerLoss(label)

    def remove(self, name):
        self.checkpoint('remove')
        self.path(name).unlink()
        self.checkpoint('removed')

    def open(self, name, mode='r'):
        file = builtins.open(self.path(name), mode, encoding=None if 'b' in mode else 'utf-8')
        if mode == 'w' and name.endswith('.meta'):
            return Marker(file, self)
        return file

    def obj(self, workspace):
        obj = object.__new__(self.cls)
        obj.storage_path = '/flash/xcard_slc_' + workspace + '.classifier'
        obj.model = 'model'
        obj.kpu = SimpleNamespace(classifier=self.factory, deinit=lambda _: None)
        obj.class_num = obj.requested_class_num = 2
        obj.sample_num = obj.requested_sample_num = 20
        obj.classifier = Native(self, 'new')
        obj.sensor = SimpleNamespace(snapshot=lambda: object())
        obj._show_message = lambda text: None
        obj.trained = False
        obj.flag_train = obj.flag_add_class = obj.flag_add_sample = 0
        return obj

    def save(self, workspace, value):
        obj = self.obj(workspace)
        obj.classifier.value = value
        obj.save_classifier(obj.storage_path)
        obj.__del__()

    def load(self, workspace):
        obj = self.obj(workspace)
        self.assertTrue(obj.load_classifier(obj.storage_path))
        result = obj.classifier.value
        obj.__del__()
        return result

    def snapshot(self, workspace):
        return {p.name: p.read_bytes() for p in self.root.glob('xcard_slc_' + workspace + '*')}

    def test_interrupted_save_preserves_last_committed_and_other_workspace(self):
        for step in ('remove', 'removed', 'data_partial', 'data_complete',
                     'marker_partial', 'marker_complete', 'marker_flush', 'marker_closed'):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.fail_at = None
                self.save('offline', 'old-a')
                self.save('offline', 'old-b')
                self.save('creative', 'creative')
                other = self.snapshot('creative')
                self.fail_at = step
                with self.assertRaises(PowerLoss):
                    self.save('offline', 'new')
                self.fail_at = None
                self.assertIn(self.load('offline'), ('old-b', 'new'))
                self.assertEqual(self.load('creative'), 'creative')
                self.assertEqual(self.snapshot('creative'), other)

    def test_corrupt_newest_recovers_old_and_preserves_it_on_next_save(self):
        self.save('offline', 'old')
        self.save('offline', 'new')
        obj = self.obj('offline')
        records = obj._workspace_records(obj.storage_path)
        newest = self.path(records[0][2])
        newest.write_bytes(b'corrupted')
        self.assertEqual(self.load('offline'), 'old')
        before = self.snapshot('offline')
        self.save('offline', 'third')
        self.assertEqual(self.load('offline'), 'third')
        self.assertEqual(self.path(records[0][2]).read_bytes(), b'corrupted')
        self.assertEqual(self.path(records[0][2] + '.meta').read_bytes(),
                         before[Path(records[0][2] + '.meta').name])
        obj.__del__()

    def test_corrupt_metadata_bytes_falls_back_to_older_slot(self):
        self.save('offline', 'old')
        self.save('offline', 'new')
        obj = self.obj('offline')
        newest = obj._workspace_records(obj.storage_path)[0][2]
        self.path(newest + '.meta').write_bytes(b'\xff\xfe\x00')
        self.assertEqual(self.load('offline'), 'old')
        obj.__del__()

    def test_corrupt_generation_keeps_metadata_and_recovers_older_slot(self):
        self.save('offline', 'old')
        self.save('offline', 'new')
        obj = self.obj('offline')
        newest = obj._workspace_records(obj.storage_path)[0][2]
        meta = self.path(newest + '.meta')
        fields = meta.read_bytes().split()
        fields[1] = b'9999'
        meta.write_bytes(b' '.join(fields) + b'\n')
        damaged = meta.read_bytes()
        self.assertEqual(self.load('offline'), 'old')
        self.save('offline', 'third')
        self.assertEqual(meta.read_bytes(), damaged)
        self.assertEqual(self.load('offline'), 'third')
        obj.__del__()

    def test_previous_metadata_format_remains_loadable(self):
        self.save('offline', 'old')
        obj = self.obj('offline')
        record = obj._workspace_records(obj.storage_path)[0]
        meta = self.path(record[2] + '.meta')
        fields = meta.read_bytes().split()
        meta.write_bytes(b'1 ' + b' '.join(fields[1:4]) + b'\n')
        self.assertEqual(self.load('offline'), 'old')
        obj.__del__()

    def test_interrupted_creative_save_preserves_offline_workspace(self):
        self.save('creative', 'old')
        self.save('offline', 'offline')
        before = self.snapshot('offline')
        self.fail_at = 'data_partial'
        with self.assertRaises(PowerLoss):
            self.save('creative', 'new')
        self.fail_at = None
        self.assertEqual(self.load('creative'), 'old')
        self.assertEqual(self.load('offline'), 'offline')
        self.assertEqual(self.snapshot('offline'), before)

    def test_interrupted_first_save_leaves_other_workspace_usable(self):
        self.save('creative', 'other')
        self.fail_at = 'data_partial'
        with self.assertRaises(PowerLoss):
            self.save('offline', 'new')
        self.fail_at = None
        self.assertTrue(self.obj('offline')._workspace_has_data(
            '/flash/xcard_slc_offline.classifier'))
        self.assertEqual(self.load('creative'), 'other')
        self.save('offline', 'retry')
        self.assertEqual(self.load('offline'), 'retry')

    def test_first_save_interrupted_during_metadata_allows_entry_and_retry(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.fail_at = None
                self.save(other, 'other-data')
                original_other = self.snapshot(other)
                self.fail_at = 'marker_partial'
                with self.assertRaises(PowerLoss):
                    self.save(workspace, 'interrupted')
                self.fail_at = None
                before = self.snapshot(workspace)
                obj = self.obj(workspace)
                messages = []
                obj._show_message = messages.append
                self.assertFalse(obj.load_classifier(obj.storage_path))
                self.assertFalse(obj.trained)
                self.assertIn('数据待恢复', messages[0])
                obj.__del__()
                self.save(workspace, 'retry')
                self.assertEqual(self.load(workspace), 'retry')
                for name, value in before.items():
                    self.assertEqual(self.path('/flash/' + name).read_bytes(), value)
                self.assertEqual(self.snapshot(other), original_other)
                for value in ('again', 'third', 'fourth'):
                    obj = self.obj(workspace)
                    obj.trained = True
                    obj.start_new_training()
                    obj.flag_add_class = 0
                    obj.classifier.value = value
                    obj.train()
                    obj.__del__()
                    self.assertEqual(self.load(workspace), value)
                    for name, data in before.items():
                        self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
                    self.assertEqual(self.snapshot(other), original_other)
                self.assertEqual(len(self.snapshot(workspace)), len(before) + 4)

    def test_actual_constructor_enters_with_partial_first_metadata(self):
        self.fail_at = 'marker_partial'
        with self.assertRaises(PowerLoss):
            self.save('offline', 'interrupted')
        self.fail_at = None
        before = self.snapshot('offline')
        env = self.cls.__init__.__globals__
        env['fm'] = SimpleNamespace(register=lambda *args, **kwargs: None,
                                    fpioa=SimpleNamespace(GPIOHS0=0, GPIOHS1=1))
        class GPIO:
            GPIOHS0, GPIOHS1, PULL_UP, IRQ_FALLING = 0, 1, 2, 3
            def __init__(self, *args): pass
            def irq(self, **kwargs): pass
            def disirq(self): pass
        env['GPIO'] = GPIO
        class KPU:
            def memtest(self): pass
            def load(self, address): return 'model'
            def classifier(self, model, classes, samples): return Native(self_test, 'empty')
            def deinit(self, model): pass
        self_test = self
        kpu = KPU()
        messages = []
        with patch.object(self.cls, 'change_camera', lambda obj: None), \
             patch.object(self.cls, '_show_message', lambda obj, text: messages.append(text)):
            obj = self.cls(kpu=kpu, lcd=object(), sensor=SimpleNamespace(snapshot=lambda: object()),
                           class_num=2, sample_num=20,
                           storage_path='/flash/xcard_slc_offline.classifier')
        self.assertFalse(obj.trained)
        self.assertIn('数据待恢复', messages[0])
        self.assertEqual(self.snapshot('offline'), before)
        obj.__del__()

    def test_expanded_slot_interruption_preserves_recovery_and_other_data(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            for step in ('data_partial', 'data_complete', 'marker_partial',
                         'marker_complete', 'marker_flush', 'marker_closed'):
                with self.subTest(workspace=workspace, step=step), tempfile.TemporaryDirectory() as tmp:
                    self.root = Path(tmp)
                    self.fail_at = None
                    self.save(other, 'other')
                    obj = self.obj(workspace)
                    self.path(obj.storage_path + '.0').write_bytes(b'unknown')
                    self.path(obj.storage_path + '.0.meta').write_bytes(b'incomplete')
                    obj.__del__()
                    self.save(workspace, 'old')
                    before, other_before = self.snapshot(workspace), self.snapshot(other)
                    self.fail_at = step
                    with self.assertRaises(PowerLoss):
                        self.save(workspace, 'new')
                    self.fail_at = None
                    self.assertIn(self.load(workspace), ('old', 'new'))
                    for name, data in before.items():
                        self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
                    self.assertEqual(self.snapshot(other), other_before)

    def test_full_slot_namespace_rejects_training_without_changing_data(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.save(other, 'other')
                obj = self.obj(workspace)
                for slot in range(obj.WORKSPACE_SLOTS):
                    self.path(obj.storage_path + '.' + str(slot)).write_bytes(b'unknown')
                before = {p.name: p.read_bytes() for p in self.root.iterdir()}
                with self.assertRaisesRegex(OSError, 'no safe save slot'):
                    obj.start_new_training()
                with self.assertRaisesRegex(OSError, 'no safe save slot'):
                    obj.save_classifier(obj.storage_path)
                self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
                self.assertEqual(self.load(other), 'other')
                obj.__del__()

    def test_full_slots_with_only_one_loadable_record_fail_before_training(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.save(workspace, 'first')
                self.save(workspace, 'second')
                self.save(other, 'other')
                obj = self.obj(workspace)
                obj.trained = True
                original_classifier = obj.classifier
                for slot in range(2, obj.WORKSPACE_SLOTS):
                    self.path(obj.storage_path + '.' + str(slot)).write_bytes(b'unknown')
                before = {p.name: p.read_bytes() for p in self.root.iterdir()}
                self.factory.rejected = 'second'
                with self.assertRaisesRegex(OSError, 'no safe save slot'):
                    obj.start_new_training()
                self.assertTrue(obj.trained)
                self.assertIs(obj.classifier, original_classifier)
                self.assertEqual(obj.flag_add_class, 0)
                self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
                self.factory.rejected = None
                obj.start_new_training()
                self.assertEqual(obj.flag_add_class, 1)
                self.assertEqual(self.load(other), 'other')
                obj.__del__()

    def test_full_slots_with_loader_io_error_preserve_all_data(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            for failed_slot in (0, 1):
                with self.subTest(workspace=workspace, failed_slot=failed_slot), tempfile.TemporaryDirectory() as tmp:
                    self.root = Path(tmp)
                    self.save(workspace, 'first')
                    self.save(workspace, 'second')
                    self.save(other, 'other')
                    obj = self.obj(workspace)
                    obj.trained = True
                    for slot in range(2, obj.WORKSPACE_SLOTS):
                        self.path(obj.storage_path + '.' + str(slot)).write_bytes(b'unknown')
                    before = {p.name: p.read_bytes() for p in self.root.iterdir()}
                    original = self.factory.load
                    def load(model, name):
                        if name == obj.storage_path + '.' + str(failed_slot):
                            raise OSError(5, 'load I/O error')
                        return original(model, name)
                    self.factory.load = load
                    with self.assertRaises(OSError):
                        obj.start_new_training()
                    self.assertTrue(obj.trained)
                    self.assertEqual(obj.flag_add_class, 0)
                    self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
                    self.factory.load = original
                    self.assertEqual(self.load(other), 'other')
                    obj.__del__()

    def test_no_space_during_new_slot_keeps_current_and_other_data(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.save(workspace, 'old')
                self.save(other, 'other')
                before, other_before = self.snapshot(workspace), self.snapshot(other)
                obj = self.obj(workspace)
                def fail_save(name):
                    self.path(name).write_bytes(b'partial')
                    raise OSError(28, 'storage full')
                obj.classifier.save = fail_save
                with self.assertRaises(OSError):
                    obj.save_classifier(obj.storage_path)
                obj.__del__()
                self.assertEqual(self.load(workspace), 'old')
                for name, data in before.items():
                    self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
                self.assertEqual(self.snapshot(other), other_before)

    def test_reenter_then_retrain_after_partial_metadata_in_both_workspaces(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.fail_at = None
                self.save(other, 'other')
                self.fail_at = 'marker_partial'
                with self.assertRaises(PowerLoss):
                    self.save(workspace, 'incomplete')
                self.fail_at = None
                before, other_before = self.snapshot(workspace), self.snapshot(other)
                obj = self.obj(workspace)
                self.assertFalse(obj.load_classifier(obj.storage_path))
                obj.start_new_training()
                obj.flag_add_class = 0
                obj.classifier.value = 'trained-again'
                obj.flag_train = 1
                obj.train()
                self.assertTrue(obj.trained)
                self.assertEqual(obj.flag_train, 0)
                obj.__del__()
                self.assertEqual(self.load(workspace), 'trained-again')
                for name, data in before.items():
                    self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
                self.assertEqual(self.snapshot(other), other_before)

    def test_stat_io_failure_does_not_overwrite_either_workspace(self):
        self.save('offline', 'old')
        self.save('creative', 'other')
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        env = self.cls._classifier_exists.__globals__
        original = env['os'].stat
        def fail_stat(name):
            if name.endswith('.0.meta'):
                raise OSError(5, 'I/O failure')
            return original(name)
        env['os'].stat = fail_stat
        with self.assertRaises(OSError):
            self.save('offline', 'new')
        env['os'].stat = original
        self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
        self.assertEqual(self.load('offline'), 'old')
        self.assertEqual(self.load('creative'), 'other')

    def test_invalid_loaded_class_count_falls_back(self):
        self.save('offline', 'old')
        self.save('offline', 'new')
        original = self.factory.load
        def load(model, name):
            candidate, count, samples = original(model, name)
            return candidate, 1 if candidate.value == 'new' else count, samples
        self.factory.load = load
        self.assertEqual(self.load('offline'), 'old')

    def test_checksum_valid_but_unloadable_newest_keeps_older_slot(self):
        self.save('offline', 'old')
        self.save('offline', 'new')
        self.factory.rejected = 'new'
        self.assertEqual(self.load('offline'), 'old')
        before = self.snapshot('offline')
        self.save('offline', 'third')
        for name, data in before.items():
            self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
        self.assertEqual(self.load('offline'), 'third')

    def test_all_committed_candidates_rejected_can_retrain_without_overwriting(self):
        for workspace, other in (('offline', 'creative'), ('creative', 'offline')):
            with self.subTest(workspace=workspace), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp)
                self.save(workspace, 'first')
                self.save(workspace, 'second')
                self.save(other, 'other')
                before, other_before = self.snapshot(workspace), self.snapshot(other)
                original = self.factory.load
                def load(model, name):
                    if name.endswith('.0') or name.endswith('.1'):
                        raise ValueError('invalid classifier')
                    return original(model, name)
                self.factory.load = load
                obj = self.obj(workspace)
                self.assertFalse(obj.load_classifier(obj.storage_path))
                obj.start_new_training()
                obj.flag_add_class = 0
                obj.classifier.value = 'retrained'
                obj.train()
                obj.__del__()
                self.assertEqual(self.load(workspace), 'retrained')
                for name, data in before.items():
                    self.assertEqual(self.path('/flash/' + name).read_bytes(), data)
                self.assertEqual(self.snapshot(other), other_before)
                self.factory.load = original

    def test_all_candidate_io_errors_do_not_start_recovery_writes(self):
        self.save('offline', 'old')
        before = self.snapshot('offline')
        self.factory.load = lambda model, name: (_ for _ in ()).throw(OSError(5, 'I/O'))
        obj = self.obj('offline')
        with self.assertRaises(OSError):
            obj.load_classifier(obj.storage_path)
        with self.assertRaises(OSError):
            obj.save_classifier(obj.storage_path)
        self.assertEqual(self.snapshot('offline'), before)
        obj.__del__()

    def test_legacy_file_survives_interrupted_first_save(self):
        obj = self.obj('offline')
        self.path(obj.storage_path).write_bytes(b'2|20|legacy')
        self.assertEqual(self.load('offline'), 'legacy')
        self.fail_at = 'data_partial'
        with self.assertRaises(PowerLoss):
            obj.save_classifier(obj.storage_path)
        self.fail_at = None
        self.assertEqual(self.load('offline'), 'legacy')
        obj.__del__()


class Marker:
    def __init__(self, file, test): self.file, self.test = file, test
    def __enter__(self): return self
    def __exit__(self, *args):
        result = self.file.__exit__(*args)
        self.test.checkpoint('marker_closed')
        return result
    def write(self, text):
        self.file.write(text[:2])
        self.file.flush()
        self.test.checkpoint('marker_partial')
        self.file.write(text[2:])
        self.test.checkpoint('marker_complete')
    def flush(self):
        self.file.flush()
        self.test.checkpoint('marker_flush')


class Native:
    def __init__(self, test, value): self.test, self.value = test, value
    def train(self): pass
    def save(self, name):
        with builtins.open(self.test.path(name), 'wb') as target:
            target.write(b'2|20|')
            target.flush()
            self.test.checkpoint('data_partial')
            target.write(self.value.encode('utf-8'))
        self.test.checkpoint('data_complete')


class Factory:
    def __init__(self, test): self.test, self.rejected = test, None
    def __call__(self, model, count, samples): return Native(self.test, 'empty')
    def load(self, model, name):
        parts = self.test.path(name).read_bytes().decode('utf-8').split('|')
        if len(parts) != 3 or not parts[2] or parts[2] == self.rejected:
            raise ValueError('invalid model')
        return Native(self.test, parts[2]), int(parts[0]), int(parts[1])


if __name__ == '__main__':
    unittest.main()

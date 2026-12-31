"""Fault injection for online face and color record replacement."""
import importlib.util
import ast
import io
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from xcard_record_test_support import mapped_store

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'xcard_record_store', PROJECT / 'builtin_py/labplus_owl_xcard/xcard_record_store.py')
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)


class PowerLoss(Exception):
    pass


class RecordStorageTests(unittest.TestCase):
    def test_record_store_is_in_frozen_module_directory_and_triggers_reconfigure(self):
        config = (PROJECT / 'config_board_labplus_owl_xcard.mk').read_text(encoding='utf-8')
        cmake = (PROJECT / 'CMakeLists.txt').read_text(encoding='utf-8')
        self.assertIn('CONFIG_BUILTIN_PY_DIR="${PROJECT_PATH}/builtin_py/labplus_owl_xcard"', config)
        self.assertIn('CMAKE_CONFIGURE_DEPENDS', cmake)
        self.assertIn('builtin_py/labplus_owl_xcard/xcard_record_store.py', cmake)
        self.assertTrue((PROJECT / 'builtin_py/labplus_owl_xcard/xcard_record_store.py').is_file())

    def test_face_and_color_enrollment_stay_old_until_complete(self):
        cases = (('face_recognization.py', 'Face_recognization', 'record_ftrs',
                  'feature_file_exits', [bytearray(b'A'), bytearray(b'B')],
                  b"bytearray(b'O')\n"),
                 ('color.py', 'Color', 'threshold_list', 'color_file_exits',
                  [(1, 2, 3, 4, 5, 6), (7, 8, 9, 10, 11, 12)],
                  b'(20, 30, -20, -10, 10, 20)\n'))
        for filename, classname, field, exists_flag, values, old in cases:
            with self.subTest(feature=classname), tempfile.TemporaryDirectory() as tmp:
                kind = 'face' if classname == 'Face_recognization' else 'color'
                path = '/flash/xcard_' + kind + '_creative.txt'
                current = Path(tmp) / Path(path).name
                offline = Path(tmp) / ('xcard_' + kind + '_offline.txt')
                builtin = Path(tmp) / 'xcard_face_builtin.txt'
                current.write_bytes(old)
                offline.write_bytes(b'offline remains\n')
                builtin.write_bytes(b'builtin remains\n')
                module = mapped_store(tmp)
                source = PROJECT / 'builtin_py/labplus_owl_xcard' / filename
                tree = ast.parse(source.read_text(encoding='utf-8'))
                node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
                env = {'time': SimpleNamespace(sleep_ms=lambda _: None),
                       'FACE_DETECTION_MODEL_ADDR': 0, 'FACE_LANDMARK_MODEL_ADDR': 0,
                       'FACE_FEATURE_MODEL_ADDR': 0,
                       'open': lambda p, *a, **kw: io.open(Path(tmp) / str(p).rsplit('/', 1)[-1], *a, **kw)}
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), env)
                cls = env[classname]
                def fresh():
                    obj = object.__new__(cls)
                    obj.record_path, obj.read_only, obj.face_source = path, False, 0
                    obj.face_num = obj._enrollment_target = 2
                    obj.index = -1
                    setattr(obj, exists_flag, 1)
                    setattr(obj, field, [])
                    obj.load_data()
                    return obj
                with patch.dict('sys.modules', {'xcard_record_store': module}):
                    obj = fresh()
                    obj.clear_data()
                    obj.save_data(values[0])
                    getattr(obj, field).append(values[0])
                    self.assertEqual(current.read_bytes(), old)
                    self.assertEqual(getattr(fresh(), field), [eval(old.strip())])
                    actual_rename = module.os.rename
                    def fail_promotion(src, dst):
                        if str(src).endswith('.new'):
                            raise OSError('injected promotion failure')
                        actual_rename(src, dst)
                    module.os.rename = fail_promotion
                    with self.assertRaises(OSError):
                        obj.save_data(values[1])
                    self.assertEqual(getattr(fresh(), field), [eval(old.strip())])
                    self.assertEqual(offline.read_bytes(), b'offline remains\n')
                    self.assertEqual(builtin.read_bytes(), b'builtin remains\n')
                    module.os.rename = actual_rename
                    obj.clear_data()
                    obj.save_data(values[0])
                    getattr(obj, field).append(values[0])
                    obj.save_data(values[1])
                    self.assertEqual(getattr(fresh(), field), values)
                    self.assertEqual(offline.read_bytes(), b'offline remains\n')
                    self.assertEqual(builtin.read_bytes(), b'builtin remains\n')

    def test_interruption_preserves_last_committed_data_and_other_files(self):
        stages = ('partial_write', 'after_write', 'before_backup', 'after_backup',
                  'before_promotion', 'after_promotion', 'before_backup_removal',
                  'after_backup_removal')
        for kind in ('face', 'color'):
            for stage in stages:
                with self.subTest(kind=kind, stage=stage), tempfile.TemporaryDirectory() as tmp:
                    path = str(Path(tmp) / ('xcard_' + kind + '_creative.txt'))
                    offline = Path(tmp) / ('xcard_' + kind + '_offline.txt')
                    other = Path(tmp) / ('xcard_' + ('color' if kind == 'face' else 'face') + '_creative.txt')
                    old = b'old record\n'
                    new = [(1, 2, 3, 4, 5, 6)]
                    expected_new = b'(1, 2, 3, 4, 5, 6)\n'
                    Path(path).write_bytes(old)
                    offline.write_bytes(b'offline records\n')
                    other.write_bytes(b'other online records\n')
                    real_open = open

                    class Target:
                        def __init__(self, file): self.file = file
                        def __enter__(self): return self
                        def __exit__(self, *args): return self.file.__exit__(*args)
                        def write(self, data):
                            if stage == 'partial_write':
                                self.file.write(data[:3])
                                raise PowerLoss()
                            result = self.file.write(data)
                            if stage == 'after_write': raise PowerLoss()
                            return result
                        def flush(self): self.file.flush()

                    def fake_open(name, mode='r', *args, **kwargs):
                        f = real_open(name, mode, *args, **kwargs)
                        return Target(f) if name == path + '.new' and mode == 'wb' else f

                    def rename(src, dst):
                        label = 'backup' if dst == path + '.bak' else 'promotion'
                        if stage == 'before_' + label: raise PowerLoss()
                        os.rename(src, dst)
                        if stage == 'after_' + label: raise PowerLoss()

                    def remove(name):
                        if name == path + '.bak' and stage == 'before_backup_removal': raise PowerLoss()
                        os.remove(name)
                        if name == path + '.bak' and stage == 'after_backup_removal': raise PowerLoss()

                    fake_os = SimpleNamespace(stat=os.stat, rename=rename, remove=remove)
                    with patch.object(store, 'os', fake_os), patch.object(store, 'open', fake_open, create=True):
                        with self.assertRaises(PowerLoss):
                            store.replace_records(path, new)
                        active = Path(store.active_path(path)).read_bytes()
                        self.assertEqual(active, expected_new if stage == 'after_backup_removal' else old)
                        self.assertEqual(offline.read_bytes(), b'offline records\n')
                        self.assertEqual(other.read_bytes(), b'other online records\n')

    def test_retry_after_interrupted_promotion_commits_new_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'xcard_face_creative.txt')
            Path(path + '.bak').write_bytes(b'old\n')
            Path(path).write_bytes(b'unconfirmed\n')
            Path(path + '.new').write_bytes(b'partial\n')
            self.assertEqual(Path(store.active_path(path)).read_bytes(), b'old\n')
            store.replace_records(path, [bytearray(b'abc')])
            self.assertEqual(Path(store.active_path(path)).read_bytes(), b"bytearray(b'abc')\n")
            self.assertFalse(Path(path + '.bak').exists())

    def test_short_write_does_not_replace_online_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'xcard_color_creative.txt')
            Path(path).write_bytes(b'previous\n')
            real_open = open
            class ShortWrite:
                def __init__(self, file): self.file = file
                def __enter__(self): return self
                def __exit__(self, *args): return self.file.__exit__(*args)
                def write(self, data): return self.file.write(data[:3])
                def flush(self): self.file.flush()
            def short_open(name, mode='r', *args, **kwargs):
                file = real_open(name, mode, *args, **kwargs)
                return ShortWrite(file) if name == path + '.new' and mode == 'wb' else file
            with patch.object(store, 'open', short_open, create=True):
                with self.assertRaisesRegex(OSError, 'incomplete'):
                    store.replace_records(path, [(1, 2, 3, 4, 5, 6)])
            self.assertEqual(Path(store.active_path(path)).read_bytes(), b'previous\n')

    def test_flush_failure_preserves_online_old_and_offline_data_then_retry_succeeds(self):
        for kind in ('face', 'color'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = str(Path(tmp) / ('xcard_' + kind + '_creative.txt'))
                offline = Path(tmp) / ('xcard_' + kind + '_offline.txt')
                Path(path).write_bytes(b'old\n')
                offline.write_bytes(b'offline\n')
                real_open = open
                class FailedFlush:
                    def __init__(self, file): self.file = file
                    def __enter__(self): return self
                    def __exit__(self, *args): return self.file.__exit__(*args)
                    def write(self, data): return self.file.write(data)
                    def flush(self): raise OSError(5, 'flush failed')
                def fail_open(name, mode='r', *args, **kwargs):
                    file = real_open(name, mode, *args, **kwargs)
                    return FailedFlush(file) if name == path + '.new' and mode == 'wb' else file
                with patch.object(store, 'open', fail_open, create=True):
                    with self.assertRaises(OSError):
                        store.replace_records(path, [(1, 2, 3, 4, 5, 6)])
                self.assertEqual(Path(store.active_path(path)).read_bytes(), b'old\n')
                self.assertEqual(offline.read_bytes(), b'offline\n')
                store.replace_records(path, [(1, 2, 3, 4, 5, 6)])
                self.assertEqual(Path(store.active_path(path)).read_bytes(), b'(1, 2, 3, 4, 5, 6)\n')
                self.assertEqual(offline.read_bytes(), b'offline\n')

    def test_readback_mismatch_and_stat_error_keep_old_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'xcard_color_creative.txt')
            Path(path).write_bytes(b'previous\n')
            real_open = open
            def corrupted_read(name, mode='r', *args, **kwargs):
                if name == path + '.new' and mode == 'rb':
                    return io.BytesIO(b'corrupted')
                return real_open(name, mode, *args, **kwargs)
            with patch.object(store, 'open', corrupted_read, create=True):
                with self.assertRaisesRegex(OSError, 'verification'):
                    store.replace_records(path, [(1, 2, 3, 4, 5, 6)])
            self.assertEqual(Path(store.active_path(path)).read_bytes(), b'previous\n')
            def stat_error(name):
                if name == path + '.bak':
                    raise OSError(5, 'I/O error')
                return os.stat(name)
            fake_os = SimpleNamespace(stat=stat_error, rename=os.rename, remove=os.remove)
            with patch.object(store, 'os', fake_os):
                with self.assertRaises(OSError):
                    store.replace_records(path, [(1, 2, 3, 4, 5, 6)])
            self.assertEqual(Path(path).read_bytes(), b'previous\n')

    def test_export_uses_recovery_backup_for_online_but_not_offline(self):
        source = PROJECT / 'examples/xcard_face_export.py'
        spec = importlib.util.spec_from_file_location('test_face_export', source)
        export = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(export)
        with tempfile.TemporaryDirectory() as tmp:
            flash, sd = Path(tmp) / 'flash', Path(tmp) / 'sd'
            flash.mkdir()
            sd.mkdir()
            (flash / 'xcard_color_creative.txt').write_bytes(b'unconfirmed\n')
            (flash / 'xcard_color_creative.txt.bak').write_bytes(b'old committed\n')
            (flash / 'xcard_color_offline.txt').write_bytes(b'builtin\n')
            module = mapped_store(str(flash))
            def path(name):
                name = str(name)
                if name.startswith('/flash/'):
                    return flash / name.rsplit('/', 1)[-1]
                if name.startswith('/sd/'):
                    return sd / name.rsplit('/', 1)[-1]
                return Path(name)
            export.open = lambda p, *a, **kw: io.open(path(p), *a, **kw)
            export.os = SimpleNamespace(listdir=lambda _: ['flash', 'sd'],
                                        stat=lambda p: os.stat(path(p)),
                                        remove=lambda p: os.remove(path(p)))
            with patch.dict('sys.modules', {'xcard_record_store': module}):
                self.assertEqual(export.export_color('creative'), '/sd/xcard_color_creative.txt')
                self.assertEqual(export.export_color('offline'), '/sd/xcard_color_offline.txt')
            self.assertEqual((sd / 'xcard_color_creative.txt').read_bytes(), b'old committed\n')
            self.assertEqual((sd / 'xcard_color_offline.txt').read_bytes(), b'builtin\n')


if __name__ == '__main__':
    unittest.main()

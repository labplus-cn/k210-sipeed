"""Exercise staged built-in color data through the camera's actual loader."""

import ast
import gc
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_xcard_boot_pack import pack
from xcard_record_test_support import mapped_store


class BuiltinColorIntegrationTests(unittest.TestCase):
    def test_staged_data_loads_and_online_rerecord_preserves_it(self):
        source = pack.PROJECT / 'builtin_py/labplus_owl_xcard/color.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        names = {'LAB_LIMITS', 'DEFAULT_THRESHOLD_MARGIN', 'BUILTIN_COLOR_NAMES'}
        nodes = [n for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id in names for t in n.targets)]
        nodes += [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Color']
        class Key:
            def irq(self, **kwargs): pass
            def disirq(self): pass
        class GPIO:
            GPIOHS0, PULL_UP, IRQ_FALLING = 0, 1, 2
            def __new__(cls, *args): return Key()
        messages = []
        env = {'gc': gc, 'GPIO': GPIO,
               'fm': SimpleNamespace(register=lambda *a, **kw: None,
                                     fpioa=SimpleNamespace(GPIOHS0=0)),
               'time': SimpleNamespace(sleep=lambda _: None, sleep_ms=lambda _: None,
                                       ticks_ms=lambda: 0, ticks_diff=lambda a, b: a - b),
               'Draw_Prompt_Line': lambda text, *a, **kw: messages.append(text) or 0,
               'Draw_CJK_String': lambda *a, **kw: None, 'PROMPT_TEXT_COLOR': (255, 255, 255)}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), env)
        cls = env['Color']
        sample = [None]
        def make_frame():
            def find_blobs(thresholds):
                t = thresholds[0]
                match = all(t[2*i] <= sample[0][i] <= t[2*i+1] for i in range(3))
                return [SimpleNamespace(pixels=lambda: 1600)] if match else []
            return SimpleNamespace(copy=lambda **kw: SimpleNamespace(find_blobs=find_blobs),
                                   draw_rectangle=lambda *a: None)
        camera, camera_env = load_camera('labplus_owl_xcard')
        camera_env['Color'] = cls
        camera.sensor = SimpleNamespace(snapshot=make_frame)
        camera.lcd = SimpleNamespace(display=lambda _: None)
        offline_init = [0xaa, 0xbb, 1, 7, 1, 1, 0, 0, 0, 0, 0xc7, 1, 0, 0]
        online_init = [0xaa, 0xbb, 1, 7, 1, 1, 0, 0, 0, 0, 0xc7, 2, 0, 0]
        add = [0xaa, 0xbb, 1, 7, 2, 1] + [0] * 8
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_dir = root / 'source'
            source_dir.mkdir()
            flash = pack.stage_xcard_default_filesystem(source_dir, root / 'flash')
            builtin = flash / 'xcard_color_offline.txt'
            online = flash / 'xcard_color_creative.txt'
            original_builtin = builtin.read_bytes()
            online.write_text('(1, 2, 3, 4, 5, 6)\n', encoding='ascii')
            original_online = online.read_bytes()
            original_open, original_listdir = open, os.listdir
            def mapped_open(path, *args, **kwargs):
                return original_open(flash / str(path).rsplit('/', 1)[-1], *args, **kwargs)
            env['open'] = mapped_open
            with patch.dict('sys.modules', {'xcard_record_store': mapped_store(str(flash))}), \
                    patch.object(os, 'listdir', lambda path: original_listdir(flash)), \
                    patch.object(cls, 'change_camera', lambda self: None):
                camera.process_cmd(offline_init)
                self.assertTrue(camera.color.read_only)
                self.assertEqual(camera.color.threshold_list,
                                 [(37, 43, 25, 40, -29, -7), (59, 76, -36, 13, 23, 40)])
                for lab, expected, label in (((40, 32, -18), 0, '蓝色'),
                                             ((67, -11, 31), 1, '绿色')):
                    sample[0] = lab
                    self.assertEqual(camera.color.recognize(), expected)
                    self.assertEqual(messages[-1], label)
                with self.assertRaises(RuntimeError):
                    camera.process_cmd(add)
                self.assertEqual(online.read_bytes(), original_online)
                self.assertEqual(builtin.read_bytes(), original_builtin)
                camera._release_mode_objects()
                camera.process_cmd(online_init)
                self.assertFalse(camera.color.read_only)
                camera.process_cmd(add)
                camera.color.save_data((20, 30, -20, -10, 10, 20))
                self.assertEqual(builtin.read_bytes(), original_builtin)
                self.assertNotEqual(online.read_bytes(), original_online)
                camera._release_mode_objects()
                camera.process_cmd(offline_init)
                self.assertEqual(len(camera.color.threshold_list), 2)
                self.assertEqual(builtin.read_bytes(), original_builtin)
                camera._release_mode_objects()


if __name__ == '__main__':
    unittest.main()

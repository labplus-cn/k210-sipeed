"""XCard button events and factory-mode pin restoration."""

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

from test_mode_initialization import load_camera
from test_xcard_classifier_workspaces import classifier_class

PROJECT = Path(__file__).resolve().parents[1]


class ButtonTests(unittest.TestCase):
    def test_classifier_irq_cleanup_rejects_queued_presses(self):
        cls = classifier_class(set())
        obj = object.__new__(cls)
        events = []
        def key(name):
            return SimpleNamespace(disirq=lambda: events.append((name, 'disable')),
                                   irq=lambda **kw: events.append((name, 'clear', kw['handler'])))
        obj.key, obj.key_b = key('S1'), key('S2')
        obj._class_irq_registered = obj._sample_irq_registered = True
        obj._class_irq_callback = obj._class_button_irq
        obj._sample_irq_callback = obj._sample_button_irq
        late_class, late_sample = obj._class_irq_callback, obj._sample_irq_callback
        obj.flag_add_class = obj.flag_add_sample = 1
        obj._class_press_seq = obj._sample_press_seq = 0
        obj.classifier = obj.model = None
        obj.__del__()
        late_class(None)
        late_sample(None)
        self.assertEqual((obj._class_press_seq, obj._sample_press_seq), (0, 0))
        self.assertEqual(events, [('S1', 'disable'), ('S1', 'clear', None), ('S1', 'disable'),
                                  ('S2', 'disable'), ('S2', 'clear', None), ('S2', 'disable')])

    def test_classifier_press_during_capture_and_stage_gating(self):
        cls = classifier_class(set())
        obj = object.__new__(cls)
        now = [1000]
        env = cls._class_button_irq.__globals__
        env['time'] = SimpleNamespace(ticks_ms=lambda: now[0], ticks_diff=lambda a, b: a - b)
        obj._class_press_seq = obj._class_press_handled = 0
        obj._sample_press_seq = obj._sample_press_handled = 0
        obj._class_press_last_ms = obj._sample_press_last_ms = None
        obj._capture_feedback = None
        obj.flag_add_class, obj.flag_add_sample, obj.flag_train = 1, 0, 0
        obj.class_num, obj.sample_num = 2, 2
        obj.model, obj.kpu = None, None
        messages, classes, samples = [], [], []
        obj._show_message = messages.append
        obj.classifier = SimpleNamespace(
            add_class_img=lambda frame: classes.append(frame) or len(classes) - 1,
            add_sample_img=lambda frame: samples.append(frame) or len(samples) - 1)
        snapshots = [0]
        def snapshot():
            snapshots[0] += 1
            if snapshots[0] == 1:
                obj._class_button_irq(None)
                obj._class_button_irq(None)
                obj._sample_button_irq(None)
            return snapshots[0]
        obj.sensor = SimpleNamespace(snapshot=snapshot)
        obj.add_class_img()
        self.assertEqual(classes, [])
        obj.add_class_img()
        self.assertEqual(len(classes), 1)
        obj.add_class_img()
        self.assertEqual(len(classes), 1)
        now[0] += 250
        obj._class_button_irq(None)
        obj.add_class_img()
        self.assertEqual(len(classes), 2)
        self.assertEqual((obj.flag_add_class, obj.flag_add_sample), (0, 1))
        obj._class_button_irq(None)
        obj._sample_button_irq(None)
        obj.add_sample_img()
        self.assertEqual(len(samples), 1)
        obj.add_sample_img()
        self.assertEqual(len(samples), 1)
        now[0] += 250
        obj._sample_button_irq(None)
        obj.add_sample_img()
        self.assertEqual(len(samples), 2)
        self.assertEqual((obj.flag_add_sample, obj.flag_train), (0, 1))

    def test_factory_rebind_restores_both_gpio_mappings(self):
        path = PROJECT / 'builtin_py/labplus_owl_xcard/board.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'button')
        calls = []
        fm = SimpleNamespace(register=lambda *a, **kw: calls.append((a, kw)),
                             fpioa=SimpleNamespace(GPIOHS0=20))
        env = {'fm': fm}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), env)
        cls = env['button']
        level = [1]
        def make(pin):
            obj = object.__new__(cls)
            obj.pin, obj.invert = pin, False
            obj.GPIO = SimpleNamespace(value=lambda: level[0])
            obj.tim = SimpleNamespace(stop=lambda: None)
            obj.curr_state = obj.pre_state = cls.KEY_DOWN
            obj.counter, obj.pressed = -3, 4
            cls.btn_list.append(obj)
            return obj
        a, b = make(13), make(12)
        camera, _ = load_camera('labplus_owl_xcard')
        camera.btn_A, camera.btn_B = a, b
        camera.sd_test = lambda: False
        camera.process_cmd([0xaa, 0xbb, 1, 1, 99, 1] + [0] * 8)
        self.assertEqual(calls, [((13, 33), {'force': True}), ((12, 32), {'force': True})])
        self.assertFalse(a.is_pressed())
        self.assertFalse(b.is_pressed())
        self.assertEqual(a.pressed, 0)
        level[0] = 0
        for _ in range(3):
            a.update()
        self.assertFalse(a.is_pressed())
        a.update()
        self.assertTrue(a.is_pressed())
        for _ in range(3):
            a.update()
        self.assertTrue(a.is_pressed())
        a.__del__()
        b.__del__()
        cls.__del__ = lambda self: None

    def test_factory_switch_releases_color_before_rebinding(self):
        camera, _ = load_camera('labplus_owl_xcard')
        events = []
        class Color:
            def __del__(self):
                if not getattr(self, 'released', False):
                    self.released = True
                    events.append('color_irq_released')
        camera.color = Color()
        camera.k210.mode = 7
        camera.btn_A = SimpleNamespace(rebind=lambda: events.append('S1_rebound'))
        camera.btn_B = SimpleNamespace(rebind=lambda: events.append('S2_rebound'))
        camera.sd_test = lambda: False
        camera.switcherMode(99)
        camera.process_cmd([0xaa, 0xbb, 1, 1, 99, 1] + [0] * 8)
        self.assertEqual(events[:3], ['color_irq_released', 'S1_rebound', 'S2_rebound'])
        self.assertEqual(camera.k210.mode, 99)

    def test_color_irq_release_error_blocks_next_mode(self):
        camera, _ = load_camera('labplus_owl_xcard')
        class Color:
            def __del__(self):
                if not getattr(self, 'failed', False):
                    self.failed = True
                    raise RuntimeError('IRQ cleanup failed')
        camera.color = Color()
        camera.k210.mode = 7
        with self.assertRaisesRegex(RuntimeError, 'mode resource release failed'):
            camera.switcherMode(99)
        self.assertTrue(camera._mode_release_failed)
        self.assertEqual(camera.k210.mode, 7)


if __name__ == '__main__':
    unittest.main()

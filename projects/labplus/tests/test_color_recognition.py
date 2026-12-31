"""Regression tests for color thresholds and matching on camera boards."""

import ast
import gc
from pathlib import Path
from types import SimpleNamespace
import unittest
import weakref
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1]
BOARDS = ("labplus_owl_2024", "labplus_owl_gansu", "labplus_owl_xcard")


def make_color(board):
    path = PROJECT / "builtin_py" / board / "color.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Color"]
    env = {"LAB_LIMITS": ((0, 100), (-128, 127), (-128, 127)),
           "gc": gc, "Draw_CJK_String": lambda *args, **kwargs: None,
           "Draw_Prompt_Line": lambda *args, **kwargs: 0, "PROMPT_TEXT_COLOR": (255, 255, 255)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), env)
    color = object.__new__(env["Color"])
    color.read_only = False
    color.threshold_margin = (5, 10, 10)
    color.roi = [135, 95, 60, 60]
    return color


class ColorRecognitionTests(unittest.TestCase):
    def test_xcard_color_press_during_snapshot_and_debounce(self):
        color = make_color("labplus_owl_xcard")
        now = [1000]
        saved = []
        env = color._color_button_irq.__func__.__globals__
        env["time"] = SimpleNamespace(ticks_ms=lambda: now[0],
                                      ticks_diff=lambda a, b: a - b)
        env["image"] = SimpleNamespace(lab_to_rgb=lambda _: (0, 0, 0))
        percentile = SimpleNamespace(l_value=lambda: 20, a_value=lambda: -10, b_value=lambda: 30)
        stats = SimpleNamespace(l_min=lambda: 20, l_max=lambda: 40,
                                a_min=lambda: -30, a_max=lambda: -10,
                                b_min=lambda: 30, b_max=lambda: 50)
        hist = SimpleNamespace(get_percentile=lambda _: percentile, get_statistics=lambda: stats)
        frame = SimpleNamespace(get_histogram=lambda **_: hist, draw_rectangle=lambda *a: frame)
        snapshots = [0]
        def snapshot():
            snapshots[0] += 1
            if snapshots[0] == 1:
                color._color_button_irq(None)
                now[0] += 10
                color._color_button_irq(None)
            return frame
        color.sensor = SimpleNamespace(snapshot=snapshot)
        color.lcd = SimpleNamespace(display=lambda _: None)
        color.save_data = saved.append
        color.threshold_list, color.index, color.flag_add = [], -1, 1
        color._color_button_sequence = color._color_button_handled = 0
        color._color_button_last_ms = None
        color._color_feedback_id, color._color_feedback_started = None, 0
        color.add_color(2)
        self.assertEqual(len(saved), 0)
        color.add_color(2)
        self.assertEqual(len(saved), 1)
        color.add_color(2)
        self.assertEqual(len(saved), 1)
        now[0] += 250
        color._color_button_irq(None)
        color.add_color(2)
        self.assertEqual(len(saved), 2)
        self.assertEqual(color.flag_add, 0)
        now[0] += 250
        color._color_button_irq(None)
        self.assertEqual(color._color_button_sequence, color._color_button_handled)

    def test_xcard_color_irq_cleanup(self):
        color = make_color("labplus_owl_xcard")
        calls = []
        color.key = SimpleNamespace(irq=lambda **kw: calls.append(("irq", kw)),
                                    disirq=lambda: calls.append(("disirq",)))
        color._color_irq_registered = True
        color.__del__()
        self.assertEqual(calls, [("disirq",), ("irq", {"handler": None}), ("disirq",)])
        color.__del__()
        self.assertEqual(len(calls), 3)

    def test_xcard_callback_lifetime(self):
        cls = type(make_color("labplus_owl_xcard"))
        env = cls.__init__.__globals__
        env["DEFAULT_THRESHOLD_MARGIN"] = (4, 8, 8)
        callbacks = []
        class FakeKey:
            def irq(self, handler=None, **kwargs):
                if handler is not None:
                    callbacks.append(weakref.ref(handler))
            def disirq(self):
                pass
        key = FakeKey()
        env["GPIO"] = type("FakeGPIO", (), {"GPIOHS0": 0, "PULL_UP": 1, "IRQ_FALLING": 2,
                                          "__new__": lambda cls, *args: key})
        env["fm"] = SimpleNamespace(fpioa=SimpleNamespace(GPIOHS0=0), register=lambda *a, **kw: None)
        env["time"] = SimpleNamespace(sleep=lambda _: None)
        with patch.object(cls, "change_camera"), patch.object(cls, "init_data"), patch.object(cls, "load_data"):
            color = cls()
        gc.collect()
        self.assertIsNotNone(callbacks[0]())
        color.__del__()
        gc.collect()
        self.assertIsNone(callbacks[0]())

    def test_xcard_samples_clean_roi_and_separates_distinct_colors(self):
        color = make_color("labplus_owl_xcard")
        color.roi = [145, 105, 40, 40]
        color.threshold_margin = (4, 8, 8)
        color.threshold_list = [(40, 42, 36, 38, -79, -77), (58, 60, -54, -52, 26, 28)]
        color.read_only = False
        color.lcd = SimpleNamespace(display=lambda _: None)
        for sample, expected in [((41, 37, -78), 0), ((59, -53, 27), 1), ((70, 0, 0), None)]:
            with self.subTest(sample=sample):
                drawn = [False]
                def copy(**kwargs):
                    self.assertEqual(kwargs['roi'], color.roi)
                    self.assertFalse(drawn[0])
                    def blobs(thresholds):
                        t = thresholds[0]
                        matches = all(t[i * 2] <= sample[i] <= t[i * 2 + 1] for i in range(3))
                        return [SimpleNamespace(pixels=lambda: 1600)] if matches else []
                    return SimpleNamespace(find_blobs=blobs)
                frame = SimpleNamespace(copy=copy, draw_rectangle=lambda *args: drawn.__setitem__(0, True))
                color.sensor = SimpleNamespace(snapshot=lambda: frame)
                self.assertEqual(color.recognize(), expected)

    def test_xcard_default_margin(self):
        path = PROJECT / "builtin_py" / "labplus_owl_xcard" / "color.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        defaults = [ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "DEFAULT_THRESHOLD_MARGIN"
                            for target in node.targets)]
        self.assertEqual(defaults, [(4, 8, 8)])
        color = make_color("labplus_owl_xcard")
        color.set_threshold_margin()
        self.assertEqual(color.threshold_margin, defaults[0])
        self.assertEqual(color._expanded_threshold((20, 40, -30, -10, 50, 60)),
                         (16, 44, -38, -2, 42, 68))

    def test_xcard_color_roi_keeps_original_center(self):
        path = PROJECT / "builtin_py" / "labplus_owl_xcard" / "color.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Attribute) and target.attr == "roi"
                               for target in node.targets)]
        self.assertEqual([ast.literal_eval(node.value) for node in assignments], [[145, 105, 40, 40]])

    def test_expand_bounds_and_clamp(self):
        for board in BOARDS:
            with self.subTest(board=board):
                color = make_color(board)
                self.assertEqual(color._expanded_threshold((20, 40, -30, -10, 50, 60)),
                                 (15, 45, -40, 0, 40, 70))
                self.assertEqual(color._expanded_threshold((1, 99, -125, 125, -120, 120)),
                                 (0, 100, -128, 127, -128, 127))
                color.set_threshold_margin(0, 0, 0)
                self.assertEqual(color._expanded_threshold((20, 40, -30, -10, 50, 60)),
                                 (20, 40, -30, -10, 50, 60))

    def test_largest_qualifying_blob_wins(self):
        scenarios = [([[2200, 100], [100]], 0),
                     ([[2200], [2500, 100]], 1),
                     ([[2000], [2000]], 0),
                     ([[1999], []], 'board-dependent'),
                     ([[999], []], 'xcard-only'),
                     ([[599], []], None),
                     ([[600], []], 'xcard-only'),
                     ([[699], []], 'xcard-only'),
                     ([[888], []], 'xcard-only'),
                     ([[889], []], 'xcard-only'),
                     ([[1000], []], 'board-dependent'),
                     ([[], []], None)]
        for board in BOARDS:
            for blob_sizes, expected in scenarios:
                with self.subTest(board=board, blobs=blob_sizes):
                    color = make_color(board)
                    color.threshold_list = [(20, 40, -30, -10, 50, 60)] * 2
                    results = iter(blob_sizes)
                    roi = SimpleNamespace(find_blobs=lambda _: [SimpleNamespace(pixels=lambda n=n: n)
                                                               for n in next(results)])
                    img = SimpleNamespace(draw_rectangle=lambda *args: None,
                                          copy=lambda **kwargs: roi)
                    color.sensor = SimpleNamespace(snapshot=lambda: img)
                    color.lcd = SimpleNamespace(display=lambda image: None)
                    if expected == 'board-dependent':
                        threshold = 600 if board == 'labplus_owl_xcard' else (1000 if board == 'labplus_owl_2024' else 2000)
                        expected = 0 if blob_sizes[0][0] >= threshold else None
                    elif expected == 'xcard-only':
                        expected = 0 if board == 'labplus_owl_xcard' else None
                    self.assertEqual(color.recognize(), expected)


if __name__ == "__main__":
    unittest.main()

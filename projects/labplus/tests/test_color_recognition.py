"""Regression tests for color thresholds and matching on camera boards."""

import ast
import gc
from pathlib import Path
from types import SimpleNamespace
import unittest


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
    def test_xcard_color_enrollment_one_record_per_press(self):
        color = make_color("labplus_owl_xcard")
        levels = iter((0, 0, 0, 1, 1, 0, 0))
        delays, saved = [], []
        env = color._color_button_pressed.__func__.__globals__
        env["time"] = SimpleNamespace(sleep_ms=delays.append, ticks_ms=lambda: 100,
                                      ticks_diff=lambda a, b: a - b)
        env["image"] = SimpleNamespace(lab_to_rgb=lambda _: (0, 0, 0))
        percentile = SimpleNamespace(l_value=lambda: 20, a_value=lambda: -10, b_value=lambda: 30)
        stats = SimpleNamespace(l_min=lambda: 20, l_max=lambda: 40,
                                a_min=lambda: -30, a_max=lambda: -10,
                                b_min=lambda: 30, b_max=lambda: 50)
        hist = SimpleNamespace(get_percentile=lambda _: percentile, get_statistics=lambda: stats)
        frame = SimpleNamespace(get_histogram=lambda **_: hist, draw_rectangle=lambda *a: frame)
        color.key = SimpleNamespace(value=lambda: next(levels))
        color.sensor = SimpleNamespace(snapshot=lambda: frame)
        color.lcd = SimpleNamespace(display=lambda _: None)
        color.save_data = saved.append
        color.threshold_list, color.index, color.flag_add = [], -1, 1
        color._color_button_armed = True
        color._color_feedback_id, color._color_feedback_started = None, 0
        for _ in range(4):
            color.add_color(2)
        self.assertEqual(len(saved), 2)
        self.assertEqual(color.threshold_list, saved)
        self.assertEqual(color.flag_add, 0)
        self.assertEqual(delays, [15, 15, 15])

    def test_xcard_s1_debounce_and_release(self):
        color = make_color("labplus_owl_xcard")
        levels = iter((0, 1, 0, 0, 0, 0, 1, 0, 1, 1, 0, 0))
        delays = []
        color.key = SimpleNamespace(value=lambda: next(levels))
        color._color_button_armed = True
        color._color_button_pressed.__func__.__globals__["time"] = SimpleNamespace(
            sleep_ms=delays.append)
        self.assertEqual([color._color_button_pressed() for _ in range(7)],
                         [False, True, False, False, False, False, True])
        self.assertEqual(delays, [15] * 5)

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
                     ([[999], []], None),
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
                        expected = 0 if board == 'labplus_owl_2024' else None
                    self.assertEqual(color.recognize(), expected)


if __name__ == "__main__":
    unittest.main()

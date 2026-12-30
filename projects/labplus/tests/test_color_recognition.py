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

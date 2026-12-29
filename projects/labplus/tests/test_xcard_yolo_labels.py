"""YOLO keeps detection boxes and host results without drawing class names."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'builtin_py/labplus_owl_xcard/yolo_detect.py'


class YoloDisplayTests(unittest.TestCase):
    def test_boxes_and_results_without_labels(self):
        tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef))
        env = {'time': SimpleNamespace(clock=lambda: SimpleNamespace(tick=lambda: None),
                                       sleep=lambda _: None)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), env)
        boxes, frames = [], []
        image = SimpleNamespace(draw_rectangle=lambda rect, **kw: boxes.append(rect))
        targets = [SimpleNamespace(rect=lambda: (1, 2, 3, 4), classid=lambda: 14,
                                   value=lambda: 0.9, objnum=lambda: 2),
                   SimpleNamespace(rect=lambda: (5, 6, 7, 8))]
        sensor = SimpleNamespace(snapshot=lambda: image)
        kpu = SimpleNamespace(run_yolo2=lambda *a: targets, deinit=lambda _: None)
        obj = object.__new__(env['YOLO_DETECT'])
        obj.sensor, obj.kpu, obj.lcd = sensor, kpu, SimpleNamespace(display=frames.append)
        obj.task, obj.clock = 1, SimpleNamespace(tick=lambda: None)
        self.assertEqual(obj.recognize(), (14, 90, 2))
        self.assertEqual(boxes, [(1, 2, 3, 4), (5, 6, 7, 8)])
        self.assertEqual(frames, [image])
        for value, expected in ((-0.1, 0), (0.29, 29), (1.2, 100)):
            targets[0].value = lambda value=value: value
            self.assertEqual(obj.recognize()[1], expected)
        targets.clear()
        self.assertEqual(obj.recognize(), (None, None, None))
        obj.__del__()


if __name__ == '__main__':
    unittest.main()

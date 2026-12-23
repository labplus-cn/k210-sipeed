"""Host simulation of the optional XCard camera boot sequence."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / 'builtin_py/labplus_owl_xcard/boot_animation.py'


class Clock:
    def __init__(self): self.now = 0
    def ticks_ms(self): return self.now
    def ticks_diff(self, a, b): return a - b
    def sleep_ms(self, ms): self.now += ms


class BootAnimationTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.displayed = []
        self.pending = False
        self.missing = set()
        self.calls = []

        def load(path, copy_to_fb):
            self.calls.append(path)
            if path in self.missing:
                raise OSError('missing frame')
            self.assertTrue(copy_to_fb)
            return path

        def stat(path):
            if path in self.missing:
                raise OSError('missing frame')
            return ()

        modules = {'image': SimpleNamespace(Image=load),
                   'os': SimpleNamespace(stat=stat),
                   'time': self.clock,
                   'gc': SimpleNamespace(collect=lambda: None)}
        spec = importlib.util.spec_from_file_location('xcard_boot_animation_test', PATH)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.module)
        self.lcd = SimpleNamespace(display=self.displayed.append)
        self.uart = SimpleNamespace(any=lambda: int(self.pending))

    def test_six_frames_and_frame_interval(self):
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, ['/flash/xboot%d.jpg' % i for i in range(6)])
        self.assertEqual(self.clock.now, 900)

    def test_missing_first_frame_uses_fallback(self):
        self.missing.add('/flash/xboot0.jpg')
        self.assertFalse(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, [])

    def test_uart_activity_stops_without_reading_input(self):
        def display(frame):
            self.displayed.append(frame)
            self.pending = True
        self.lcd.display = display
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, ['/flash/xboot0.jpg'])
        self.assertTrue(self.pending)
        self.assertEqual(self.clock.now, 0)

    def test_missing_later_frame_uses_fallback(self):
        self.missing.add('/flash/xboot2.jpg')
        self.assertFalse(self.module.play(self.lcd, self.uart))
        self.assertEqual(len(self.displayed), 2)


if __name__ == '__main__':
    unittest.main()

"""Host simulation of the optional XCard camera boot sequence."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / 'builtin_py/labplus_owl_xcard/boot_animation.py'
BOOT_PATH = PATH.with_name('_boot.py')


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

    def test_uart_pending_before_first_frame_skips_static_fallback(self):
        self.pending = True
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.displayed, [])
        self.assertTrue(self.pending)
        self.assertEqual(self.clock.now, 0)

    def test_missing_later_frame_uses_fallback(self):
        self.missing.add('/flash/xboot2.jpg')
        self.assertFalse(self.module.play(self.lcd, self.uart))
        self.assertEqual(len(self.displayed), 2)

    def test_frame_error_with_uart_pending_skips_fallback(self):
        def fail(path, copy_to_fb):
            self.pending = True
            raise OSError('bad frame')
        self.module.image.Image = fail
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertTrue(self.pending)
        self.assertEqual(self.displayed, [])

    def test_download_button_is_processed_before_animation_import(self):
        class DownloadModeReached(Exception): pass
        class GPIO:
            GPIO0 = GPIO1 = GPIO2 = GPIOHS1 = GPIOHS2 = OUT = IN = 0
            def __init__(self, *args): pass
            def value(self, *args): return 0
        class DownloadClock:
            def ticks_ms(self): return 0
            def sleep_ms(self, ms):
                if ms == 50:
                    raise DownloadModeReached()
        shown = []
        clock = DownloadClock()
        image = SimpleNamespace(Image=lambda: SimpleNamespace(draw_string=lambda *a, **kw: None))
        lcd = SimpleNamespace(init=lambda **kw: None, rotation=lambda _: None,
                              display=shown.append, deinit=lambda: None)
        fm = SimpleNamespace(register=lambda *a, **kw: None,
                             fpioa=SimpleNamespace(GPIO0=0, GPIO1=1, GPIO2=2,
                                                   GPIOHS1=3, GPIOHS2=4))
        modules = {'os': SimpleNamespace(listdir=lambda _: ['sd'], chdir=lambda _: None),
                   'sys': SimpleNamespace(path=[]), 'time': clock, 'utime': clock,
                   'Maix': SimpleNamespace(GPIO=GPIO), 'fpioa_manager': SimpleNamespace(fm=fm),
                   'lcd': lcd, 'image': image,
                   'display': SimpleNamespace(Draw_CJK_String=lambda *a, **kw: None,
                                              PROMPT_TEXT_COLOR=(255, 204, 0))}
        with patch.dict(sys.modules, modules):
            with self.assertRaises(DownloadModeReached):
                exec(compile(BOOT_PATH.read_text(encoding='utf-8'), str(BOOT_PATH), 'exec'), {})
        self.assertEqual(len(shown), 1)


if __name__ == '__main__':
    unittest.main()

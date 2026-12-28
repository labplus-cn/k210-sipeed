"""Host simulation of the optional XCard camera boot sequence."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_mode_protocol_end_to_end import Endpoint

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

    def test_twelve_frames_and_frame_interval(self):
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, ['/flash/xboot%d.jpg' % i for i in range(12)])
        self.assertEqual(self.clock.now, 1800)

    def test_missing_first_frame_uses_fallback(self):
        self.missing.add('/flash/xboot0.jpg')
        self.assertFalse(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, [])

    def test_uart_activity_does_not_interrupt_or_consume_input(self):
        def display(frame):
            self.displayed.append(frame)
            self.pending = True
        self.lcd.display = display
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.displayed, ['/flash/xboot%d.jpg' % i for i in range(12)])
        self.assertTrue(self.pending)
        self.assertEqual(self.clock.now, 1800)

    def test_uart_pending_before_first_frame_does_not_interrupt(self):
        self.pending = True
        self.assertTrue(self.module.play(self.lcd, self.uart))
        self.assertEqual(self.calls, ['/flash/xboot%d.jpg' % i for i in range(12)])
        self.assertTrue(self.pending)
        self.assertEqual(self.clock.now, 1800)

    def test_uart_frames_remain_untouched_during_playback(self):
        buffer = bytearray(b'\xaa\xbb\x01\x01\xff\x00\x00\x00\x00\x00\x00\x00\x65')
        uart = SimpleNamespace(any=lambda: len(buffer))
        before = bytes(buffer)
        self.assertTrue(self.module.play(self.lcd, uart))
        self.assertEqual(bytes(buffer), before)
        self.assertEqual(len(self.displayed), 12)

    def test_buffered_reset_and_handshake_after_full_playback(self):
        # Exercise the XCard camera's actual parser with commands arriving while
        # its listener is not running, including the second boot after reset.
        class DeviceReset(BaseException):
            pass

        host, uart = Endpoint(), Endpoint()
        host.peer, uart.peer = uart, host
        camera, env = load_camera('labplus_owl_xcard')
        camera.uart = uart
        del camera._uart_read_pending
        env['machine'] = SimpleNamespace(reset=lambda: (_ for _ in ()).throw(DeviceReset()))

        def command(action):
            frame = bytearray((0xAA, 0xBB, 1, 1, action, 0, 0, 0, 0, 0, 0, 0, 0))
            frame.append(sum(frame) & 0xff)
            host.write(frame)

        def reset_during_animation(ms):
            self.clock.now += ms
            if self.clock.now % 100 == 0:
                command(0xFF)

        self.clock.sleep_ms = reset_during_animation
        self.assertTrue(self.module.play(self.lcd, uart))
        self.assertEqual(len(self.displayed), 12)
        self.assertEqual(len(uart.rx), 18 * 14)
        with self.assertRaises(DeviceReset):
            camera.uart_handle()
        self.assertEqual(host.read()[2:5], bytes((1, 1, 0xFF)))

        # Reset clears the old UART buffer. A fresh handshake arriving during
        # the next animation is processed when the new listener starts.
        uart.rx.clear()
        camera, _ = load_camera('labplus_owl_xcard')
        camera.uart = uart
        del camera._uart_read_pending
        self.displayed.clear()
        self.clock.sleep_ms = lambda ms: setattr(self.clock, 'now', self.clock.now + ms)
        command(0x00)
        self.assertTrue(self.module.play(self.lcd, uart))
        self.assertEqual(len(self.displayed), 12)
        camera.uart_handle()
        self.assertEqual(host.read()[2:5], bytes((1, 1, 0x00)))
        command(0x01)
        camera.uart_handle()
        self.assertEqual(host.read()[2:5], bytes((1, 1, 0x01)))

    def test_full_playback_reaches_sensor_setup_and_uart_listener(self):
        modes = ((3, 'yolo_detect', 'YOLO_DETECT', 2),
                 (5, 'fac', 'Face_recognization', 3),
                 (6, 'slc', 'Self_learning_classifier', 3),
                 (7, 'color', 'Color', 3),
                 (11, 'kpu_model', 'KPU_KMODEL', 3),
                 (17, 'cnn_mnist', 'CNN_MNIST', 2))
        for mode, attr, constructor, recognize_action in modes:
            with self.subTest(mode=mode):
                self.displayed.clear()
                self.clock.now = 0
                self._check_startup_and_mode(mode, attr, constructor, recognize_action)

    def _check_startup_and_mode(self, mode, attr, constructor, recognize_action):
        camera, env = load_camera('labplus_owl_xcard')
        camera_class = type(camera)
        events = []
        host = Endpoint()
        del camera._uart_read_pending

        def command(mode, action, data=()):
            frame = bytearray((0xAA, 0xBB, 1, mode, action, 0, 0, 0, 0, 0, 0, 0, 0))
            frame[5:5 + len(data)] = bytes(data)
            frame.append(sum(frame) & 0xff)
            host.write(frame)

        def model_command():
            payload = b'0xC50000|192|192'
            header = bytes((0xAA, 0xBB, 2, 11, 2, 0, 0, 0))
            host.write(header + bytes((len(payload),)) + payload +
                       bytes(((sum(header) + sum(payload)) & 0xff,)))

        class Sensor:
            QVGA, RGB565 = 1, 2
            def reset(self, **kwargs):
                events.append(('module_cached', 'boot_animation' in sys.modules))
                events.append('sensor.reset')
            def __getattr__(self, name):
                return lambda *args, **kwargs: events.append('sensor.' + name)

        class UART(Endpoint):
            UART2 = 2
            def __init__(self, *args):
                super().__init__()
                self.peer, host.peer = host, self
            def init(self, *args, **kwargs):
                self.read_buf_len = kwargs['read_buf_len']
                events.append('uart.init')

        self.lcd.init = lambda **kwargs: None
        self.lcd.rotation = lambda value: None
        def display(frame):
            self.displayed.append(frame)
            events.append('frame')
            if len(self.displayed) == 1:
                command(1, 0)
        self.lcd.display = display
        def make_model(**kwargs):
            events.append(('model', constructor, kwargs))
            return SimpleNamespace(flag_add=0, flag_add_class=0, flag_add_sample=0,
                                   flag_train=0, face_source=0, read_only=False)
        env.update(sys=sys, fm=SimpleNamespace(register=lambda *a, **kw: None,
                                      fpioa=SimpleNamespace(UART2_TX=1, UART2_RX=2)),
                   UART=UART, lcd=self.lcd, sensor=Sensor(), kpu=object(),
                   image=SimpleNamespace(Image=lambda path, copy_to_fb: path),
                   LED=lambda *a: None, button=lambda *a: None,
                   BUILTIN_TARGET_MODEL_ADDR=0xC50000)
        env[constructor] = make_model
        def listen(instance):
            events.append('uart.listen')
            instance.uart_handle()
        camera_class.uart_listen = listen
        with patch.dict(sys.modules, {'boot_animation': self.module}):
            camera_class.__init__(camera)
        self.assertEqual(camera.uart.read_buf_len, 4096)
        self.assertEqual(events.count('frame'), 13)
        self.assertEqual(self.displayed[-1], '/flash/xboot11.jpg')
        self.assertLess(events.index('uart.init'), events.index('frame'))
        self.assertLess(events.index('frame'), events.index('sensor.reset'))
        self.assertGreater(max(i for i, event in enumerate(events) if event == 'frame'),
                           events.index('sensor.reset'))
        self.assertLess(events.index('sensor.run'), events.index('uart.listen'))
        self.assertIn(('module_cached', False), events)
        self.assertEqual(host.read()[2:5], bytes((1, 1, 0)))
        if mode == 11:
            model_command()
        elif mode == 5:
            command(mode, 1, (2, 80, 1, 0, 0, 0xC7, 2, 0))
        elif mode == 6:
            command(mode, 1, (2, 20, 1, 0, 0, 0xC7, 2, 0))
        elif mode == 7:
            command(mode, 1, (0, 0, 1, 0, 0, 0xC7, 2, 0))
        else:
            command(mode, 1)
        camera.uart_handle()
        self.assertEqual(camera.k210.mode, mode)
        self.assertIsNotNone(getattr(camera, attr))
        model_event = next(event for event in events if isinstance(event, tuple) and event[0] == 'model')
        self.assertIs(model_event[2]['sensor'], camera.sensor)
        self.assertIs(model_event[2]['lcd'], camera.lcd)
        reply = host.read()
        self.assertEqual(len(reply), 12)
        self.assertEqual(reply[2:7], bytes((1, 1, 0xFD, mode, 1)))
        self.assertEqual(reply[-1], sum(reply[:-1]) & 0xff)
        command(mode, recognize_action)
        camera.uart_handle()
        flags = {3: 'flag_yolo_recognize', 5: 'flag_fac_recognize',
                 6: 'flag_slc_recognize', 7: 'flag_color_recognize',
                 11: 'flag_kpu_recognize', 17: 'flag_mnist_recognize'}
        self.assertEqual(getattr(camera.k210, flags[mode]), 1)
        command(1, 0xFC, (mode, 42))
        camera.uart_handle()
        reply = host.read()
        self.assertEqual(len(reply), 12)
        self.assertEqual(reply[2:8], bytes((1, 1, 0xFD, mode, 1, 42)))
        self.assertEqual(reply[-1], sum(reply[:-1]) & 0xff)

    def test_missing_later_frame_uses_fallback(self):
        self.missing.add('/flash/xboot2.jpg')
        self.assertFalse(self.module.play(self.lcd, self.uart))
        self.assertEqual(len(self.displayed), 2)

    def test_frame_error_with_uart_pending_uses_fallback(self):
        def fail(path, copy_to_fb):
            self.pending = True
            raise OSError('bad frame')
        self.module.image.Image = fail
        self.assertFalse(self.module.play(self.lcd, self.uart))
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

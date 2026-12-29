"""Host simulation of the XCard single-image boot logo."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
from test_mode_protocol_end_to_end import Endpoint

BOOT_PATH = Path(__file__).resolve().parents[1] / 'builtin_py/labplus_owl_xcard/_boot.py'


class BootLogoTests(unittest.TestCase):
    def setUp(self):
        self.displayed = []
        self.lcd = SimpleNamespace(display=self.displayed.append)

    def test_logo_and_fallback(self):
        _, env = load_camera('labplus_owl_xcard')
        calls = []
        missing = set()
        def load(path, copy_to_fb):
            calls.append(path)
            self.assertTrue(copy_to_fb)
            if path in missing:
                raise OSError('missing')
            return path
        env['image'] = SimpleNamespace(Image=load)
        self.assertTrue(env['show_boot_logo'](self.lcd))
        self.assertEqual(self.displayed, ['/flash/gansu.jpg'])
        missing.add('/flash/gansu.jpg')
        self.assertFalse(env['show_boot_logo'](self.lcd))
        self.assertEqual(calls, ['/flash/gansu.jpg', '/flash/gansu.jpg'])

    def test_status_and_logo_error_use_unified_text_style(self):
        _, env = load_camera('labplus_owl_xcard')
        calls = []
        frame = object()
        env['image'] = SimpleNamespace(Image=lambda *args, **kwargs: frame)
        env['Draw_CJK_String'] = lambda *args, **kwargs: calls.append((args, kwargs))
        env['show_text_screen'](self.lcd, '检测中')
        self.assertTrue(env['show_boot_logo'](self.lcd, '启动失败'))
        self.assertEqual(self.displayed, [frame, frame])
        self.assertEqual([args[0] for args, _ in calls], ['检测中', '启动失败'])
        for args, kwargs in calls:
            self.assertIs(args[3], frame)
            self.assertEqual(kwargs, {'color': (255, 255, 255), 'scale': 2,
                                      'outline_width': 1})

    def test_logo_reaches_sensor_setup_and_uart_listener(self):
        modes = ((3, 'yolo_detect', 'YOLO_DETECT', 2),
                 (5, 'fac', 'Face_recognization', 3),
                 (6, 'slc', 'Self_learning_classifier', 3),
                 (7, 'color', 'Color', 3),
                 (11, 'kpu_model', 'KPU_KMODEL', 3),
                 (17, 'cnn_mnist', 'CNN_MNIST', 2))
        for mode, attr, constructor, recognize_action in modes:
            with self.subTest(mode=mode):
                self.displayed.clear()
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
        camera_class.__init__(camera)
        self.assertEqual(camera.uart.read_buf_len, 4096)
        self.assertEqual(events.count('frame'), 2)
        self.assertEqual(self.displayed[-1], '/flash/gansu.jpg')
        self.assertLess(events.index('uart.init'), events.index('frame'))
        self.assertLess(events.index('frame'), events.index('sensor.reset'))
        self.assertGreater(max(i for i, event in enumerate(events) if event == 'frame'),
                           events.index('sensor.reset'))
        self.assertLess(events.index('sensor.run'), events.index('uart.listen'))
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

    def test_download_button_still_enters_download_mode(self):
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
        events = []
        clock = DownloadClock()
        def make_image(*args, **kwargs):
            self.assertEqual(args, ())  # No logo file is loaded in download mode.
            return SimpleNamespace(clear=lambda: events.append('clear'),
                                   draw_string=lambda *a, **kw: events.append('text'))
        image = SimpleNamespace(Image=make_image)
        lcd = SimpleNamespace(init=lambda **kw: None, rotation=lambda _: None,
                              display=shown.append, deinit=lambda: None)
        fm = SimpleNamespace(register=lambda *a, **kw: None,
                             fpioa=SimpleNamespace(GPIO0=0, GPIO1=1, GPIO2=2,
                                                   GPIOHS1=3, GPIOHS2=4))
        modules = {'os': SimpleNamespace(listdir=lambda _: ['sd'], chdir=lambda _: None),
                   'sys': SimpleNamespace(path=[]), 'time': clock, 'utime': clock,
                   'Maix': SimpleNamespace(GPIO=GPIO), 'fpioa_manager': SimpleNamespace(fm=fm),
                   'lcd': lcd, 'image': image,
                   'display': SimpleNamespace(Draw_CJK_String=lambda *a, **kw: events.append(a[0]),
                                              PROMPT_TEXT_COLOR=(255, 204, 0))}
        with patch.dict(sys.modules, modules):
            with self.assertRaises(DownloadModeReached):
                exec(compile(BOOT_PATH.read_text(encoding='utf-8'), str(BOOT_PATH), 'exec'), {})
        self.assertEqual(len(shown), 1)
        self.assertEqual(events, ['clear', '进入烧录模式', 'In download mode.'])


if __name__ == '__main__':
    unittest.main()

"""CNN digit mode and confirmation without camera hardware."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

from test_mode_protocol_end_to_end import AI, pair

PROJECT = Path(__file__).resolve().parents[1]
BOARDS = ('labplus_owl_2024', 'labplus_owl_xcard')


class Image:
    def __init__(self): self.resize_calls = []
    def copy(self, **kw): return self
    def to_grayscale(self): return self
    def get_histogram(self): return self
    def get_percentile(self, p): return SimpleNamespace(value=lambda: 220 if p > .5 else 20)
    def resize(self, *args): self.resize_calls.append(args); return self
    def invert(self): pass
    def strech_char(self, value): pass
    def pix_to_ai(self): pass
    def draw_rectangle(self, *args, **kwargs): pass
    def draw_string(self, *args, **kwargs): pass


class CNNTests(unittest.TestCase):
    def test_five_frames_and_release(self):
        for board in BOARDS:
            with self.subTest(board=board):
                path = PROJECT / 'builtin_py' / board / 'cnn_mnist.py'
                env = {}
                exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), env)
                calls = []
                reset_calls = []
                sensor_calls = []
                orientation_calls = []
                frames = []
                def snapshot():
                    frame = Image()
                    frames.append(frame)
                    return frame
                sensor = SimpleNamespace(RGB565=1, QVGA=2, snapshot=snapshot,
                    reset=lambda **kw: reset_calls.append(kw), set_pixformat=lambda x: None,
                    set_framesize=lambda x: None, set_windowing=lambda x: None,
                    set_vflip=lambda x: orientation_calls.append(('vflip', x)),
                    set_hmirror=lambda x: orientation_calls.append(('hmirror', x)),
                    run=lambda value: sensor_calls.append(('run', value)),
                    skip_frames=lambda *args, **kw: sensor_calls.append(('skip', args, kw)))
                output = [0, 12] + [0] * 8
                set_outputs = []
                kpu = SimpleNamespace(load=lambda path: 'task', set_outputs=lambda *a: set_outputs.append(a) or True,
                    forward=lambda *a: output, deinit=lambda task: calls.append(task))
                model = env['CNN_MNIST'](sensor, kpu, SimpleNamespace(display=lambda img: None))
                self.assertEqual(reset_calls, [{'freq': 24000000}])
                self.assertEqual(orientation_calls, [('vflip', 0), ('hmirror', 0)])
                self.assertEqual(sensor_calls, [('run', 1), ('skip', (30,), {})])
                confirm_frames = 3 if board == 'labplus_owl_xcard' else 5
                for _ in range(confirm_frames - 1):
                    self.assertEqual(model.recognize(), (None, 0))
                self.assertEqual(model.recognize(), (1, 100))
                if board == 'labplus_owl_xcard':
                    self.assertEqual(len(set_outputs), 1)
                    self.assertTrue(all(frame.resize_calls == [(112, 112)] for frame in frames))
                else:
                    self.assertEqual(len(set_outputs), 1)
                model.__del__()
                self.assertEqual(calls, ['task'])

    def test_xcard_init_rejects_invalid_output_shape_and_releases_model(self):
        path = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'cnn_mnist.py'
        env = {}
        exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), env)
        sensor = SimpleNamespace(RGB565=1, QVGA=2, snapshot=Image,
            reset=lambda **kw: None, set_pixformat=lambda x: None,
            set_framesize=lambda x: None, set_windowing=lambda x: None,
            set_vflip=lambda x: None, set_hmirror=lambda x: None,
            run=lambda value: None, skip_frames=lambda *args, **kw: None)
        released = []
        kpu = SimpleNamespace(load=lambda path: 'task', set_outputs=lambda *args: False,
                              deinit=lambda task: released.append(task))
        with self.assertRaisesRegex(ValueError, 'output shape'):
            env['CNN_MNIST'](sensor, kpu, SimpleNamespace(display=lambda img: None))
        self.assertEqual(released, ['task'])

    def test_xcard_requires_three_consecutive_confident_frames(self):
        path = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'cnn_mnist.py'
        env = {}
        exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), env)
        sensor = SimpleNamespace(RGB565=1, QVGA=2, snapshot=Image,
            reset=lambda **kw: None, set_pixformat=lambda x: None,
            set_framesize=lambda x: None, set_windowing=lambda x: None,
            set_vflip=lambda x: None, set_hmirror=lambda x: None,
            run=lambda value: None, skip_frames=lambda *args, **kw: None)
        output = [[0, 12] + [0] * 8]
        kpu = SimpleNamespace(load=lambda path: 'task', set_outputs=lambda *args: True, forward=lambda *a: output[0],
                              deinit=lambda task: None)
        model = env['CNN_MNIST'](sensor, kpu, SimpleNamespace(display=lambda img: None))
        for _ in range(2):
            self.assertEqual(model.recognize(), (None, 0))
        output[0] = [0] * 10
        self.assertEqual(model.recognize(), (None, 0))
        output[0] = [0, 12] + [0] * 8
        for _ in range(2):
            self.assertEqual(model.recognize(), (None, 0))
        self.assertEqual(model.recognize(), (1, 100))
        model.__del__()

    def test_host_camera_init_and_result(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, _, _, _ = pair(board)
                tree = ast.parse(AI.read_text(encoding='utf-8'))
                node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'CNN_MNIST')
                env = host.cnn_mnist_init.__func__.__globals__
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(AI), 'exec'), env)
                device.process_cmd.__func__.__globals__['CNN_MNIST'] = lambda **kw: SimpleNamespace(__del__=lambda: None)
                self.assertTrue(host.cnn_mnist_init())
                self.assertEqual(host.mode, 17)
                device.AI_Uart_CMD(1, 17, 2, [5, 98])
                host.uart_thread()
                self.assertEqual((host.cnn_mnist.id, host.cnn_mnist.max_score), (5, .98))
                device.AI_Uart_CMD(1, 17, 2, [255])
                host.uart_thread()
                self.assertEqual((host.cnn_mnist.id, host.cnn_mnist.max_score), (None, 0))

    def test_xcard_real_model_adapter_initializes_and_returns_digit_over_uart(self):
        host, device, _, _, _ = pair('labplus_owl_xcard')
        host_env = host.cnn_mnist_init.__func__.__globals__
        tree = ast.parse(AI.read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'CNN_MNIST')
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(AI), 'exec'), host_env)
        source = PROJECT / 'builtin_py' / 'labplus_owl_xcard' / 'cnn_mnist.py'
        model_env = {}
        exec(compile(source.read_text(encoding='utf-8'), str(source), 'exec'), model_env)
        device.process_cmd.__func__.__globals__['CNN_MNIST'] = model_env['CNN_MNIST']
        images, loaded = [], []
        def snapshot():
            image = Image()
            images.append(image)
            return image
        device.sensor = SimpleNamespace(RGB565=1, QVGA=2, snapshot=snapshot,
            reset=lambda **kw: None, set_pixformat=lambda value: None,
            set_framesize=lambda value: None, set_windowing=lambda value: None,
            set_vflip=lambda value: None, set_hmirror=lambda value: None,
            run=lambda value: None, skip_frames=lambda *args, **kw: None)
        device.kpu = SimpleNamespace(load=lambda address: loaded.append(address) or 'task',
            set_outputs=lambda *args: True,
            forward=lambda *args: [0, 12] + [0] * 8,
            deinit=lambda task: None)
        device.lcd = SimpleNamespace(display=lambda image: None)
        self.assertTrue(host.cnn_mnist_init())
        self.assertEqual(loaded, [0x610000])
        for _ in range(device.cnn_mnist.CONFIRM_FRAMES - 1):
            self.assertEqual(device.cnn_mnist.recognize(), (None, 0))
        digit, score = device.cnn_mnist.recognize()
        device.AI_Uart_CMD(1, 17, 2, [digit, score])
        host.uart_thread()
        self.assertEqual((host.cnn_mnist.id, host.cnn_mnist.max_score), (1, 1.0))
        self.assertTrue(all(image.resize_calls == [(112, 112)] for image in images))
        device.cnn_mnist.__del__()

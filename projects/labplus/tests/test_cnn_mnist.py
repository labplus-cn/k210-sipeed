"""CNN digit mode and confirmation without camera hardware."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

from test_mode_protocol_end_to_end import AI, pair

PROJECT = Path(__file__).resolve().parents[1]
BOARDS = ('labplus_owl_2024', 'labplus_owl_xcard')


class Image:
    def copy(self, **kw): return self
    def to_grayscale(self): return self
    def get_histogram(self): return self
    def get_percentile(self, p): return SimpleNamespace(value=lambda: 220 if p > .5 else 20)
    def resize(self, *args): return self
    def invert(self): pass
    def strech_char(self, value): pass
    def pix_to_ai(self): pass
    def draw_rectangle(self, *args, **kwargs): pass
    def draw_string(self, *args, **kwargs): pass


class CNNTests(unittest.TestCase):
    def test_ten_frames_and_release(self):
        for board in BOARDS:
            with self.subTest(board=board):
                path = PROJECT / 'builtin_py' / board / 'cnn_mnist.py'
                env = {}
                exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), env)
                calls = []
                reset_calls = []
                sensor_calls = []
                orientation_calls = []
                sensor = SimpleNamespace(RGB565=1, QVGA=2, snapshot=Image,
                    reset=lambda **kw: reset_calls.append(kw), set_pixformat=lambda x: None,
                    set_framesize=lambda x: None, set_windowing=lambda x: None,
                    set_vflip=lambda x: orientation_calls.append(('vflip', x)),
                    set_hmirror=lambda x: orientation_calls.append(('hmirror', x)),
                    run=lambda value: sensor_calls.append(('run', value)),
                    skip_frames=lambda *args, **kw: sensor_calls.append(('skip', args, kw)))
                kpu = SimpleNamespace(load=lambda path: 'task', set_outputs=lambda *a: True,
                    forward=lambda *a: [0, 12] + [0] * 8, deinit=lambda task: calls.append(task))
                model = env['CNN_MNIST'](sensor, kpu, SimpleNamespace(display=lambda img: None))
                self.assertEqual(reset_calls, [{'freq': 24000000}])
                self.assertEqual(orientation_calls, [('vflip', 0), ('hmirror', 0)])
                self.assertEqual(sensor_calls, [('run', 1), ('skip', (30,), {})])
                for _ in range(9): self.assertEqual(model.recognize(), (None, 0))
                self.assertEqual(model.recognize(), (1, 100))
                model.__del__()
                self.assertEqual(calls, ['task'])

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

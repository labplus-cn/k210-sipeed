"""Host simulations for the separate hardware score-check examples."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera

ROOT = Path(__file__).resolve().parents[3].parent
XCARD = ROOT / 'x_card/docs/ai-camera/examples/xcard-k210-score-check.py'
ESP = ROOT / 'labplus_mpython_esp32s3/examples/xcard_ledong_v2/score_consistency_test.py'
PROBE = Path(__file__).resolve().parents[1] / 'examples/xcard_face_confirm_probe.py'


class StopExample(BaseException):
    pass


class ScoreExampleTests(unittest.TestCase):
    def test_xcard_examples_report_new_results(self):
        for mode in ('face', 'digit'):
            with self.subTest(mode=mode):
                class FakeCamera:
                    def __init__(self, **kw):
                        self.state, self.mode, self.last_error = 'stopped', None, None
                        self.closed = False
                    def connect(self): self.state = 'ready'
                    def set_mode(self, value, **kw): self.mode, self.state = value, 'ready'
                    def recognize(self): self.state = 'recognizing'
                    def poll(self):
                        if self.state != 'recognizing': return None
                        self.state = 'ready'
                        if mode == 'digit': return {'id': 1, 'score': .99}
                        return {'status': 2, 'id': 0, 'source': 0, 'score': .94}
                    def release(self, **kw): self.state, self.mode = 'ready', None
                    def close(self): self.closed = True
                calls = [0]
                def should_stop():
                    calls[0] += 1
                    return calls[0] > 3
                api = ModuleType('ai_camera')
                api.AICamera, api.CNN_MNIST, api.FACE_RECOGNIZE = FakeCamera, 17, 5
                api.OFFLINE, api.ONLINE, api.FACE_DATA_USER, api.FACE_DATA_BUILTIN = 1, 2, 0, 1
                clock = SimpleNamespace(ticks_ms=lambda: 100, ticks_diff=lambda a, b: a - b,
                                        sleep_ms=lambda _: None)
                modules = {'ai_camera': api, 'xcard': SimpleNamespace(should_stop=should_stop), 'time': clock}
                src = XCARD.read_text(encoding='utf-8').replace('TEST_MODE = "face"', 'TEST_MODE = "' + mode + '"')
                env, output = {}, io.StringIO()
                with patch.dict(sys.modules, modules), contextlib.redirect_stdout(output):
                    exec(compile(src, str(XCARD), 'exec'), env)
                self.assertIn('99.0%' if mode == 'digit' else '94.0%', output.getvalue())
                self.assertTrue(env['camera'].closed)

    def test_esp_examples_report_updated_results(self):
        for mode in ('face', 'digit'):
            with self.subTest(mode=mode):
                class FakeCamera:
                    def __init__(self, **kw):
                        self.connected, self.last_error = True, None
                        self.xcard_protocol_supported, self.mode_init_confirmed = True, True
                        self.mode, self._result_updated_at, self.stopped = 1, None, False
                    def receive(self): self._result_updated_at = 100
                    def cnn_mnist_init(self):
                        self.mode = 17
                        self.cnn_mnist = SimpleNamespace(id=1, max_score=.99, recognize=self.receive)
                    def face_recognize_init(self, **kw):
                        self.mode = 5
                        self.fcr = SimpleNamespace(status=2, id=0, source=0, max_score=.94,
                                                   recognize=self.receive)
                    def stop(self): self.stopped = True
                api = ModuleType('xcard_camera')
                api.XCardCamera, api.OFFLINE, api.ONLINE = FakeCamera, 1, 2
                api.FACE_DATA_USER, api.FACE_DATA_BUILTIN = 0, 1
                pins = ModuleType('mpython')
                pins.Pin = SimpleNamespace(P1=1, P0=0)
                def finish(_): raise StopExample()
                modules = {'xcard_camera': api, 'mpython': pins, 'time': SimpleNamespace(sleep_ms=finish)}
                src = ESP.read_text(encoding='utf-8').replace("TEST_MODE = 'face'", "TEST_MODE = '" + mode + "'")
                env, output = {}, io.StringIO()
                with patch.dict(sys.modules, modules), contextlib.redirect_stdout(output):
                    with self.assertRaises(StopExample): exec(compile(src, str(ESP), 'exec'), env)
                self.assertIn('99.0%' if mode == 'digit' else '94.0%', output.getvalue())
                self.assertTrue(env['camera'].stopped)

    def test_probe_preserves_real_confirmation_result(self):
        camera, env = load_camera('labplus_owl_xcard')
        env['FACE_RESULT_REGISTERED'] = 2
        clock = SimpleNamespace(ticks_ms=lambda: 1)
        spec = importlib.util.spec_from_file_location('face_probe', PROBE)
        probe = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'time': clock}): spec.loader.exec_module(probe)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            probe.install(camera)
            self.assertIsNone(camera._stable_face_result(2, 0, 94, source=0))
            self.assertIsNone(camera._stable_face_result(2, 0, 94, source=0))
            self.assertEqual(camera._stable_face_result(2, 0, 94, source=0), (2, 0, 94))
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        for line, count, emitted in zip(lines, (1, 2, 3), (0, 0, 1)):
            self.assertIn('count %d confirmed %d' % (count, emitted), line)


if __name__ == '__main__':
    unittest.main()

"""Runtime failures must reach the host without masquerading as no detection."""
import ast
import gc
from pathlib import Path
from types import SimpleNamespace
import unittest

from test_mode_protocol_end_to_end import pair

PROJECT = Path(__file__).resolve().parents[1]
BOARDS = ('labplus_owl_2024', 'labplus_owl_xcard')


def failing(*args, **kwargs):
    raise RuntimeError('inference failed')


def load_model(board, filename, name):
    path = PROJECT / 'builtin_py' / board / filename
    tree = ast.parse(path.read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    env = {'gc': gc, 'Draw_CJK_String': lambda *a, **kw: None,
           'time': SimpleNamespace(sleep=lambda n: None, sleep_ms=lambda n: None)}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id.startswith(('FACE_RESULT_', 'FACE_DETECTION_MODEL_',
                                                    'FACE_LANDMARK_MODEL_', 'FACE_FEATURE_MODEL_'))):
            env[node.targets[0].id] = ast.literal_eval(node.value)
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), 'exec'), env)
    return object.__new__(env[name])


class RuntimeErrorTests(unittest.TestCase):
    def test_model_errors_propagate_instead_of_empty_results(self):
        cases = (('self_learning_classifier.py', 'Self_learning_classifier'),)
        for board in BOARDS:
            board_cases = cases
            if board != 'labplus_owl_xcard':
                board_cases += (('color.py', 'Color_Extractor'), ('qrcode.py', 'Apriltag'))
                board_cases += (('guidepost.py', 'Guidepost'),
                                ('kpu_kmodel.py', 'KPU_YOLO_KMODEL'))
            for filename, name in board_cases:
                with self.subTest(board=board, name=name):
                    model = load_model(board, filename, name)
                    model.sensor = SimpleNamespace(snapshot=failing)
                    model.img = None
                    model.lcd = SimpleNamespace()
                    if name == 'Guidepost':
                        model.clock = SimpleNamespace(tick=lambda: None)
                    method = model.predict if name == 'Self_learning_classifier' else model.recognize
                    with self.assertRaisesRegex(RuntimeError, 'inference failed'):
                        method()

    def test_internal_inference_failures_propagate(self):
        for board in BOARDS:
            cases = (('self_learning_classifier.py', 'Self_learning_classifier', 'predict'),)
            if board != 'labplus_owl_xcard':
                cases += (('guidepost.py', 'Guidepost', 'forward'),
                          ('kpu_kmodel.py', 'KPU_YOLO_KMODEL', 'run_yolo2'))
            for filename, name, attribute in cases:
                with self.subTest(board=board, name=name):
                    model = load_model(board, filename, name)
                    model.sensor = SimpleNamespace(snapshot=lambda: object())
                    model.img = None
                    model.lcd = SimpleNamespace()
                    model.task = None
                    model.clock = SimpleNamespace(tick=lambda: None)
                    model.kpu = SimpleNamespace(**{attribute: failing})
                    model.classifier = SimpleNamespace(predict=failing)
                    model.trained = True
                    method = model.predict if name == 'Self_learning_classifier' else model.recognize
                    with self.assertRaisesRegex(RuntimeError, 'inference failed'):
                        method()

    def test_face_registration_and_landmark_preserve_original_error(self):
        for board in BOARDS:
            with self.subTest(board=board):
                model = load_model(board, 'face_recognization.py', 'Face_recognization')
                face = SimpleNamespace(rect=lambda: (0, 0, 1, 1), x=lambda: 0,
                                       y=lambda: 0, w=lambda: 1, h=lambda: 1)
                face_image = SimpleNamespace(pix_to_ai=lambda: None)
                image = SimpleNamespace(draw_rectangle=lambda *a: None,
                    cut=lambda *a: SimpleNamespace(resize=lambda *a: face_image))
                model.sensor = SimpleNamespace(snapshot=lambda: image)
                model.clock = SimpleNamespace(tick=lambda: None)
                model.task_fd = model.task_ld = None
                model.kpu = SimpleNamespace(run_yolo2=failing, deinit=lambda x: None)
                with self.assertRaisesRegex(RuntimeError, 'inference failed'):
                    model.add_face()
                model.kpu = SimpleNamespace(run_yolo2=lambda *args: [face],
                                            forward=failing, deinit=lambda x: None)
                with self.assertRaisesRegex(RuntimeError, 'inference failed'):
                    model.face_recognize()

    def test_no_detection_remains_a_normal_empty_result(self):
        for board in BOARDS:
            with self.subTest(board=board):
                if board != 'labplus_owl_xcard':
                    yolo = load_model(board, 'kpu_kmodel.py', 'KPU_YOLO_KMODEL')
                    yolo.sensor = SimpleNamespace(snapshot=lambda: object())
                    yolo.kpu = SimpleNamespace(run_yolo2=lambda *a: None)
                    yolo.lcd = SimpleNamespace(display=lambda image: None)
                    yolo.task = None
                    self.assertEqual(yolo.recognize(), (None, None))
                if board != 'labplus_owl_xcard':
                    tag = load_model(board, 'qrcode.py', 'Apriltag')
                    tag.sensor = SimpleNamespace(snapshot=lambda: SimpleNamespace(find_apriltags=lambda **kw: []))
                    tag.lcd = SimpleNamespace(display=lambda image: None)
                    tag.tag_families = 0
                    self.assertEqual(tag.recognize(), (None, None))

    def test_runtime_error_clears_current_result_and_preserves_diagnostic(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, camera, _, _, _ = pair(board)
                host.mode = 3
                host.yolo_detect = SimpleNamespace(id=4, max_score=.9, objnum=1)
                camera._send_uart_error(3, 0, 'inference failed')
                host.uart_thread()
                self.assertEqual((host.yolo_detect.id, host.yolo_detect.max_score,
                                  host.yolo_detect.objnum), (None, 0, 0))
                self.assertEqual(host.last_error, 'inference failed')
                self.assertEqual(host.last_error_mode, 3)

    def test_other_mode_error_does_not_clear_active_result(self):
        host, camera, _, _, _ = pair(BOARDS[0])
        host.mode = 3
        host.yolo_detect = SimpleNamespace(id=4, max_score=.9, objnum=1)
        camera._send_uart_error(4, 0, 'old mode')
        host.uart_thread()
        self.assertEqual(host.yolo_detect.id, 4)
        self.assertEqual(host.last_error, 'old mode')

    def test_legacy_error_frame_is_still_received(self):
        host, camera, _, _, _ = pair('labplus_owl_gansu')
        host.mode = 3
        host.yolo_detect = SimpleNamespace(id=4, max_score=.9, objnum=1)
        camera._send_uart_error(3, 0, 'legacy error')
        host.uart_thread()
        self.assertIsNone(host.yolo_detect.id)
        self.assertEqual((host.last_error, host.last_error_mode), ('legacy error', 3))

    def test_rate_limit_does_not_suppress_a_distinct_error(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, camera, _, uart, _ = pair(board)
                env = camera.uart_handle.__func__.__globals__
                now = [1000]
                env['time'].ticks_ms = lambda: now[0]
                env['time'].ticks_diff = lambda a, b: a - b
                self.assertTrue(camera._send_runtime_uart_error(3, 'first'))
                self.assertFalse(camera._send_runtime_uart_error(3, 'first'))
                self.assertTrue(camera._send_runtime_uart_error(3, 'second'))
                self.assertTrue(camera._send_runtime_uart_error(4, 'second'))
                now[0] += 1000
                self.assertTrue(camera._send_runtime_uart_error(4, 'second'))
                self.assertEqual(len(uart.frames), 4)

    def test_invalid_camera_command_reports_error(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, camera, tx, rx, _ = pair(board)
                env = camera.uart_handle.__func__.__globals__
                env['time'].ticks_ms = lambda: 1000
                env['time'].ticks_diff = lambda a, b: a - b
                camera.process_cmd = failing
                env_host = host.uart_thread.__func__.__globals__
                env_host['AI_Uart_CMD'](host.uart, 1, 3, 2)
                host.uart_thread()
                self.assertIn('inference failed', host.last_error or '')

    def test_every_recognition_mode_reports_failure_through_its_real_loop(self):
        modes = ((2, 'mnist', 'mnist', 'flag_mnist_recognize'),
                 (17, 'cnn_mnist', 'cnn_mnist', 'flag_mnist_recognize'),
                 (3, 'yolo_detect', 'yolo_detect', 'flag_yolo_recognize'),
                 (4, 'face_detect', 'face_detect', 'flag_face_detection'),
                 (5, 'fac', 'fcr', 'flag_fac_recognize'),
                 (6, 'slc', 'slc', 'flag_slc_recognize'),
                 (7, 'color', 'color', 'flag_color_recognize'),
                 (8, 'qrcode', 'qrcode', 'flag_qrcode_recognize'),
                 (10, 'guidepost', 'guidepost', 'flag_guidepost_recognize'),
                 (11, 'kpu_model', 'kpu_model', 'flag_kpu_recognize'),
                 (12, 'track', 'track', 'flag_track_recognize'),
                 (13, 'color_statistics', 'color_statistics', 'flag_color_statistics_recognize'),
                 (14, 'color_ex', 'color_extracto', 'flag_color_ex_recognize'),
                 (15, 'apriltag', 'apriltag', 'flag_apriltag_recognize'),
                 (16, 'kpu_yolo_model', 'kpu_yolo_model', 'flag_kpu_yolol_recognize'))
        class StopLoop(BaseException):
            pass
        for board in BOARDS:
            board_modes = modes
            if board == 'labplus_owl_xcard':
                board_modes = tuple(item for item in modes
                                    if item[0] not in (2, 8, 10, 11, 12, 13, 14, 15, 16))
            for mode, camera_attr, host_attr, flag in board_modes:
                with self.subTest(board=board, mode=mode):
                    host, camera, _, _, _ = pair(board)
                    env = camera.uart_listen.__func__.__globals__
                    env['time'].ticks_ms = lambda: 1000
                    env['time'].ticks_diff = lambda a, b: a - b
                    calls = []
                    def poll_once():
                        if calls:
                            raise StopLoop()
                        calls.append(1)
                    camera.uart_handle = poll_once
                    camera.k210.mode = mode
                    setattr(camera.k210, flag, 1)
                    camera_model = SimpleNamespace(recognize=failing, face_recognize=failing,
                        predict=failing, flag_add=0, flag_add_class=0, flag_add_sample=0,
                        flag_train=0, candidate=3, confirm_count=5)
                    setattr(camera, camera_attr, camera_model)
                    host.mode = mode
                    host_model = SimpleNamespace(id=3, max_score=.8, objnum=1, face_num=1,
                        x=1, y=1, cx=1, cy=1, w=1, h=1, pixels=1, count=1, code=1,
                        info='old', L=1, A=1, B=1, tag_family=1, tag_id=1, threshold=6)
                    setattr(host, host_attr, host_model)
                    with self.assertRaises(StopLoop):
                        camera.uart_listen()
                    host.uart_thread()
                    self.assertIn('inference failed', host.last_error or '')
                    self.assertEqual(host.last_error_mode, mode)
                    self.assertIsNone(host_model.id)


if __name__ == '__main__':
    unittest.main()

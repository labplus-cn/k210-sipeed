"""Recognition expiry and host/device configuration compatibility."""
import ast
import gc
from pathlib import Path
from types import SimpleNamespace
import unittest

from test_mode_protocol_end_to_end import AI, pair


class ResultFreshnessAndConfigTests(unittest.TestCase):
    def test_result_expires_and_is_refreshed_by_matching_frames(self):
        host, camera, _, uart, _ = pair('labplus_owl_2024')
        clock = host.uart_thread.__func__.__globals__['time']
        now = [100]
        clock.ticks_ms = lambda: now[0]
        host.mode = 3
        host.yolo_detect = SimpleNamespace(id=None, max_score=0, objnum=0)
        camera.AI_Uart_CMD(1, 3, 2, [2, 90, 1])
        host.uart_thread()
        self.assertEqual(host.yolo_detect.id, 2)
        now[0] = 2999 + 100
        host.uart_thread()
        self.assertEqual(host.yolo_detect.id, 2)
        camera.AI_Uart_CMD(1, 4, 2, [1, 90])  # Other modes must not refresh.
        host.uart_thread()
        now[0] = 3100
        host.uart_thread()
        self.assertEqual((host.yolo_detect.id, host.yolo_detect.max_score,
                          host.yolo_detect.objnum), (None, 0, 0))
        camera.AI_Uart_CMD(1, 3, 2, [3, 80, 1])
        host.uart_thread()
        self.assertEqual(host.yolo_detect.id, 3)

    def test_all_result_fields_are_cleared_without_touching_configuration(self):
        for mode, attr in ((2, 'mnist'), (17, 'cnn_mnist'), (3, 'yolo_detect'),
                           (4, 'face_detect'), (5, 'fcr'), (6, 'slc'),
                           (7, 'color'), (8, 'qrcode'), (9, 'asr'),
                           (10, 'guidepost'), (11, 'kpu_model'), (12, 'track'),
                           (13, 'color_statistics'), (14, 'color_extracto'),
                           (15, 'apriltag'), (16, 'kpu_yolo_model')):
            with self.subTest(mode=mode):
                host, _, _, _, _ = pair('labplus_owl_2024')
                clock = host.uart_thread.__func__.__globals__['time']
                clock.ticks_ms = lambda: 3000
                host.mode = mode
                model = SimpleNamespace(id=5, info='old', max_score=0.8,
                    objnum=2, face_num=2, x=1, y=1, cx=1, cy=1, w=1, h=1,
                    pixels=1, count=1, code=1, L=1, A=1, B=1,
                    tag_family=1, tag_id=1, result=1, threshold=6)
                setattr(host, attr, model)
                host._result_updated_at = 0
                host.uart_thread()
                self.assertIsNone(model.id)
                self.assertIsNone(model.info)
                self.assertIsNone(model.x)
                self.assertIsNone(model.tag_id)
                self.assertEqual(model.threshold, 6)
                if mode == 4:
                    self.assertEqual(model.face_num, 0)
                if mode == 13:
                    self.assertEqual(model.data, [[None]*5]*3)
                    self.assertEqual(model.line_get_regression_data, [None]*8)
                if mode == 14:
                    self.assertEqual(model.LAB_Data, [None]*3)

    def test_timeout_can_be_changed_or_disabled(self):
        host, _, _, _, _ = pair('labplus_owl_2024')
        host.uart_thread.__func__.__globals__['time'].ticks_ms = lambda: 99999
        host.mode = 7
        host.color = SimpleNamespace(id=1)
        host._result_updated_at = 0
        host.result_timeout_ms = None
        host.uart_thread()
        self.assertEqual(host.color.id, 1)
        host.result_timeout_ms = 500
        host.uart_thread()
        self.assertIsNone(host.color.id)

    def test_expiry_uses_wrapping_clock_and_ignores_wrong_frame_type(self):
        host, camera, _, _, _ = pair('labplus_owl_2024')
        clock = host.uart_thread.__func__.__globals__['time']
        now = [900]
        clock.ticks_ms = lambda: now[0]
        clock.ticks_diff = lambda a, b: ((a - b + 2048) % 4096) - 2048
        host.result_timeout_ms = 500
        host.mode = 3
        host.yolo_detect = SimpleNamespace(id=None, max_score=0, objnum=0)
        now[0] = 3900
        camera.AI_Uart_CMD(1, 3, 2, [2, 90, 1])
        host.uart_thread()
        now[0] = 200
        camera.AI_Uart_CMD_String(cmd=3, cmd_type=2, str_buf='[]')
        host.uart_thread()
        self.assertEqual(host.yolo_detect.id, 2)
        now[0] = 304  # 500 ms after 3900 on a 4096 ms clock.
        host.uart_thread()
        self.assertIsNone(host.yolo_detect.id)

    def test_sensor_flip_wire_order_matches_current_and_gansu_firmware(self):
        for board in ('labplus_owl_2024', 'labplus_owl_xcard', 'labplus_owl_gansu'):
            for vflip, mirror in ((1, 0), (0, 1)):
                with self.subTest(board=board, vflip=vflip, mirror=mirror):
                    host, camera, _, _, _ = pair(board)
                    host.sensor_config(1, 1, 1, 240, 240, vflip, mirror,
                                       0, 0, 0, 0, 0, 24000000, 0)
                    self.assertEqual((camera._vflip, camera._hmirror), (vflip, mirror))

    def test_threshold_round_trip_and_legacy_host_default(self):
        for board in ('labplus_owl_2024', 'labplus_owl_xcard'):
            with self.subTest(board=board):
                host, camera, uart, _, _ = pair(board)
                host_env = host.uart_thread.__func__.__globals__
                tree = ast.parse(AI.read_text(encoding='utf-8'))
                cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                           and node.name == 'Self_learning_classfier')
                exec(compile(ast.Module(body=[cls], type_ignores=[]), str(AI), 'exec'), host_env)
                device_env = camera.uart_handle.__func__.__globals__
                captured = []
                device_env['Self_learning_classifier'] = lambda **kw: captured.append(kw) or SimpleNamespace()
                if board == 'labplus_owl_xcard':
                    # XCard fixes the distance at 6; reject other wire values.
                    host._self_learning_classifier_init(3, 15, 11.5, 1)
                    self.assertEqual(captured, [])
                    host._self_learning_classifier_init(3, 15, 6, 1)
                    self.assertEqual(uart.frames[-1][5:10], bytes((3, 15, 1, 60, 0xA5)))
                    self.assertEqual(captured[-1]['threshold'], 6)
                else:
                    host._self_learning_classifier_init(3, 15, 11.5, 1)
                    self.assertEqual(uart.frames[-1][5:10], bytes((3, 15, 1, 115, 0xA5)))
                    self.assertEqual(captured[-1]['threshold'], 11.5)
                # A legacy host leaves unused bytes zero.
                camera._uart_rx.extend(bytes((0xAA, 0xBB, 1, 6, 1, 3, 15, 1, 0, 0, 0, 0, 0, (0xAA+0xBB+1+6+1+3+15+1)&255)))
                camera.uart_handle()
                self.assertEqual(captured[-1]['threshold'], 6)

    def test_legacy_camera_result_is_filtered_at_host(self):
        host, camera, _, uart, _ = pair('labplus_owl_gansu')
        host.mode = 6
        host.slc = SimpleNamespace(id=None, max_score=None, threshold=3)
        camera.AI_Uart_CMD(1, 6, 3, [2, 32])
        host.uart_thread()
        self.assertEqual((host.slc.id, host.slc.max_score), (None, None))
        camera.AI_Uart_CMD(1, 6, 3, [2, 29])
        host.uart_thread()
        self.assertEqual((host.slc.id, host.slc.max_score), (2, 2.9))

    def test_camera_predict_applies_the_configured_distance(self):
        for board in ('labplus_owl_2024', 'labplus_owl_xcard'):
            with self.subTest(board=board):
                path = (Path(__file__).resolve().parents[1] / 'builtin_py' / board
                        / 'self_learning_classifier.py')
                tree = ast.parse(path.read_text(encoding='utf-8'))
                cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
                env = {'gc': gc, 'Draw_CJK_String': lambda *a, **kw: None,
                       'PROMPT_TEXT_COLOR': (255, 204, 0)}
                exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), 'exec'), env)
                model = object.__new__(env['Self_learning_classifier'])
                model.sensor = SimpleNamespace(snapshot=lambda: object())
                model.lcd = SimpleNamespace(display=lambda image: None)
                model.classifier = SimpleNamespace(predict=lambda image: (2, 4.3))
                model.trained = True
                if board == "labplus_owl_xcard":
                    model.classifier = SimpleNamespace(predict=lambda image: (2, 6.1))
                    self.assertEqual(model.predict(), (None, None))
                    model.classifier = SimpleNamespace(predict=lambda image: (2, 6))
                    self.assertEqual(model.predict(), (2, 6))
                    continue
                model.threshold = 4.2
                self.assertEqual(model.predict(), (None, None))
                model.threshold = 4.3
                self.assertEqual(model.predict(), (2, 4.3))

    def test_threshold_validation(self):
        host, _, _, _, _ = pair('labplus_owl_2024')
        for value in (-1, 25.6, 0.15, float('nan'), '6'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                host._validate_slc_threshold(value)
        for value in (0, 6, 11.5, 25.5):
            host._validate_slc_threshold(value)


if __name__ == '__main__':
    unittest.main()

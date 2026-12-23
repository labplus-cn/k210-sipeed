"""Exercise the actual host and camera UART protocols together without hardware."""

import ast
from contextlib import redirect_stdout
import gc
from io import StringIO
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest

from test_mode_initialization import BOARDS, load_camera


PROJECT = Path(__file__).resolve().parents[3]
COMMON = PROJECT.parent / "labplus_mpython_esp32s3/port/file_system/common"
PUBLIC = COMMON / "lib/k210_ai/public.py"
DRIVER = COMMON / "smartcamera_new.py"
AI = COMMON / "lib/k210_ai/ai.py"


class Endpoint:
    def __init__(self):
        self.rx = bytearray()
        self.peer = None
        self.on_write = None
        self.frames = []

    def write(self, data):
        frame = bytes(data)
        self.frames.append(frame)
        self.peer.rx.extend(frame)
        if self.on_write:
            self.on_write()

    def any(self):
        return len(self.rx)

    def read(self, count=None):
        if count is None:
            count = len(self.rx)
        data = bytes(self.rx[:count])
        del self.rx[:count]
        return data


def host_driver():
    clock = SimpleNamespace(sleep=lambda _: None, sleep_ms=lambda _: None,
                            ticks_ms=lambda: 0, ticks_diff=lambda a, b: a - b)
    env = {"gc": gc, "time": clock, "Pin": SimpleNamespace(P15=15, P16=16),
           "_thread": SimpleNamespace(allocate_lock=threading.Lock)}
    public_tree = ast.parse(PUBLIC.read_text(encoding="utf-8"))
    nodes = [n for n in public_tree.body if isinstance(n, ast.Assign) and
             all(isinstance(t, ast.Name) for t in n.targets) and
             isinstance(n.value, (ast.Constant, ast.Dict, ast.List))]
    nodes += [n for n in public_tree.body if isinstance(n, ast.FunctionDef) and
              n.name in ("CheckCode", "uart_handle", "AI_Uart_CMD", "AI_Uart_CMD_String")]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(PUBLIC), "exec"), env)
    for node in ast.parse(DRIVER.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if (name.endswith("_RETRIES") or name in ("RESULT_TIMEOUT_MS", "SN_READ_TIMEOUT_MS")
                    or name.startswith("FACTORY_")):
                env[name] = ast.literal_eval(node.value)
        if ((isinstance(node, ast.ClassDef) and node.name in ("_CameraUART", "_ModeUART"))
                or (isinstance(node, ast.FunctionDef) and node.name == "_control_operation")):
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(DRIVER), "exec"), env)
    for path, name in ((AI, "FACE_DETECT"), (AI, "KPU_MODEL"), (DRIVER, "SmartCamera")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
        exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), "exec"), env)
    host = object.__new__(env["SmartCamera"])
    host.mode = env["DEFAULT_MODE"]
    host.connected = True
    host.lock = False
    host.last_error = None
    host._uart_rx = [bytearray()]
    host._uart_guard = threading.Lock()
    host._control_guard = threading.Lock()
    host._uart_tx_guard = threading.Lock()
    host._uart_generation = 0
    host._model_parameters = {}
    host._face_parameters = (1, 80)
    host.slc_parameter = [3, 15, 11, 1]
    return host


def pair(board, fail=False):
    host = host_driver()
    device, env = load_camera(board)
    env["lcd"] = device.lcd
    device.lcd.GREEN = 3
    host_uart, device_uart = Endpoint(), Endpoint()
    host_uart.peer, device_uart.peer = device_uart, host_uart
    host.uart, device.uart = host_uart, device_uart
    host._uart_device = host_uart
    del device._uart_read_pending
    host_uart.on_write = device.uart_handle
    events = []

    class Face:
        def __init__(self, **kwargs):
            if fail:
                raise RuntimeError("model failed")
            self.live = True
            events.append("load")

        def __del__(self):
            if getattr(self, "live", False):
                self.live = False
                events.append("release")

    env["FACE_DETECT"] = Face
    return host, device, host_uart, device_uart, events


class EndToEndProtocolTests(unittest.TestCase):
    def test_late_host_handshakes_through_normal_camera_listener(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, rx, events = pair(board)
                device.uart_handle()  # The camera can poll before the host connects.
                device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xFF)
                self.assertTrue(host.wait_for_ai_init())
                self.assertTrue(host.connected)
                self.assertEqual([frame[4] for frame in tx.frames], [0xFF, 0, 1, 0xFC])
                self.assert_status_query(tx.frames, rx.frames, 0, 1)
                self.assertEqual(events, [])
                self.assertTrue(host.face_detect_init(1))
                self.assertEqual(events, ["load"])

    def test_legacy_protocol_probe_accepts_matching_status_zero(self):
        host, device, tx, _, _ = pair(BOARDS[0])
        device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xFF)
        def reply_like_previous_firmware():
            frame = tx.frames[-1]
            if frame[4:6] == bytes((0xFC, 0)):
                device.uart.read()
                device.AI_Uart_CMD(1, 1, 0xFD, [0, 0, frame[6]])
            else:
                device.uart_handle()
        tx.on_write = reply_like_previous_firmware
        self.assertTrue(host.wait_for_ai_init())
        self.assertTrue(host.connected)

    def test_legacy_handshake_fallback_and_cnn_rejection(self):
        host, device, tx, _, events = pair(BOARDS[0])
        device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xFF)
        def ignore_capability_probe():
            if tx.frames[-1][4] == 0xFC:
                device.uart.read()
            else:
                device.uart_handle()
        tx.on_write = ignore_capability_probe
        self.assertTrue(host.wait_for_ai_init())
        self.assertTrue(host.connected)
        self.assertFalse(host.mode_confirmation_supported)
        self.assertFalse(host.lock)
        self.assertEqual([frame[4] for frame in tx.frames], [0xFF, 0, 1, 0xFC, 0xFC, 0xFC])
        self.assertEqual(events, [])
        with self.assertRaisesRegex(RuntimeError, 'CNN digit mode requires'):
            host.cnn_mnist_init()
        self.assertTrue(host.connected)
        self.assertTrue(host.face_detect_init(1))
        self.assertFalse(host.mode_init_confirmed)
        self.assertEqual(events, ['load'])

    def assert_frames_valid(self, frames, header, size):
        for frame in frames:
            self.assertEqual(frame[:2], header)
            self.assertEqual(len(frame), size)
            self.assertEqual(sum(frame[:-1]) & 255, frame[-1])

    def assert_status_query(self, requests, replies, mode, status):
        queries = [frame for frame in requests if frame[2:5] == bytes((1, 1, 0xFC))]
        self.assertTrue(queries, "host must query status with a nonce")
        query = queries[-1]
        self.assertEqual(query[5], mode)
        self.assertTrue(any(frame[2:8] == bytes((1, 1, 0xFD, mode, status, query[6]))
                            for frame in replies), "status reply must echo the query nonce")

    def test_switch_success_uses_real_frames_and_ack(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, rx, events = pair(board)
                self.assertTrue(host.switcher_mode(4, 1))
                self.assertEqual((host.mode, device.k210.mode), (4, 4))
                self.assertTrue(host.connected)
                self.assertEqual(events, ["load"])
                self.assert_frames_valid(tx.frames, b"\xaa\xbb", 14)
                self.assert_frames_valid(rx.frames, b"\xbb\xaa", 12)
                self.assert_status_query(tx.frames, rx.frames, 4, 1)

    def test_device_model_exception_reaches_host_and_clears_state(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, rx, events = pair(board, fail=True)
                with self.assertRaisesRegex(RuntimeError, "initialization failed.*model failed"):
                    host.switcher_mode(4, 1)
                self.assertFalse(host.connected)
                self.assertEqual((host.mode, device.k210.mode), (1, 1))
                self.assertIsNone(device.face_detect)
                self.assert_status_query(tx.frames, rx.frames, 4, 0)
                self.assert_frames_valid(tx.frames, b"\xaa\xbb", 14)
                fixed = [frame for frame in rx.frames if frame[2] == 1]
                self.assert_frames_valid(fixed, b"\xbb\xaa", 12)
                error, = [frame for frame in rx.frames if frame[2] in (2, 3)]
                frame_type = 2 if board == "labplus_owl_gansu" else 3
                self.assertEqual(error[:6], bytes((0xbb, 0xaa, frame_type, 1, 0xfb, 4)))
                self.assertEqual(len(error), 22 + error[20])
                self.assertEqual(error[21:-1], b"model failed")
                self.assertEqual(error[-1], 0xab if frame_type == 2 else sum(error[:-1]) & 0xff)

    def test_same_mode_retry_releases_and_reloads(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, rx, events = pair(board)
                self.assertTrue(host.switcher_mode(4, 1))
                old = host.face_detect
                self.assertTrue(host.switcher_mode(4, 1))
                self.assertTrue(old.lock)
                self.assertEqual(events, ["load", "release", "load"])
                self.assertEqual((host.mode, device.k210.mode), (4, 4))
                queries = [f for f in tx.frames if f[2:6] == bytes((1, 1, 0xFC, 4))]
                self.assertEqual(len(queries), 2)
                self.assertNotEqual(queries[0][6], queries[1][6])
                for query in queries:
                    self.assertTrue(any(f[2:8] == bytes((1, 1, 0xFD, 4, 1, query[6])) for f in rx.frames))
                self.assert_frames_valid(tx.frames, b"\xaa\xbb", 14)
                self.assert_frames_valid(rx.frames, b"\xbb\xaa", 12)

    def test_custom_model_uses_real_string_frame_and_ack(self):
        for board in ('labplus_owl_2024',):
            with self.subTest(board=board):
                host, device, tx, rx, _ = pair(board)
                env = device.process_cmd.__func__.__globals__
                kwargs_seen = []
                def model(**kwargs):
                    kwargs_seen.append(kwargs)
                    return SimpleNamespace()
                env["KPU_KMODEL"] = model
                self.assertTrue(host.kmodel_init(1, "/sd/test.kmodel", 128, 128))
                self.assertEqual((host.mode, device.k210.mode), (11, 11))
                self.assertEqual(kwargs_seen[0]["model"], "/sd/test.kmodel")
                string_frame = next(f for f in tx.frames if f[2] == 2)
                self.assertEqual(string_frame[:5], bytes((0xaa, 0xbb, 2, 11, 2)))
                self.assertEqual(string_frame[8], len(string_frame) - 10)
                self.assertEqual(string_frame[9:-1], b"/sd/test.kmodel|128|128")
                self.assertEqual((sum(string_frame[:8]) + sum(string_frame[9:-1])) & 255,
                                 string_frame[-1])
                self.assert_status_query(tx.frames, rx.frames, 11, 1)
                self.assert_frames_valid(rx.frames, b"\xbb\xaa", 12)

    def test_device_rejects_invalid_fixed_frame_checksum(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, rx, events = pair(board)
                corrupted = bytearray((0xaa, 0xbb, 1, 4, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0))
                self.assertNotEqual(sum(corrupted[:-1]) & 255, corrupted[-1])
                host.uart.write(corrupted)
                self.assertEqual(events, [])
                self.assertEqual(device.k210.mode, 1)
                self.assertEqual(rx.frames, [])

    def test_stale_ack_nonce_cannot_confirm_new_switch(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, _, _ = pair(board)
                def forward_except_query():
                    frame = tx.frames[-1]
                    if frame[2:5] != bytes((1, 1, 0xFC)):
                        device.uart_handle()
                        return
                    device.uart.rx.clear()
                    stale = bytearray((0xbb, 0xaa, 1, 1, 0xFD, frame[5], 1,
                                       (frame[6] + 1) & 255, 0, 0, 0))
                    stale.append(sum(stale) & 255)
                    host.uart.rx.extend(stale)
                tx.on_write = forward_except_query
                with self.assertRaisesRegex(RuntimeError, "timed out"):
                    host.switcher_mode(4, 1)
                self.assertFalse(host.connected)

    def test_lost_same_mode_init_does_not_reuse_previous_success(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, tx, _, events = pair(board)
                self.assertTrue(host.switcher_mode(4, 1))
                def drop_init():
                    if tx.frames[-1][2:5] == bytes((1, 4, 1)):
                        device.uart.rx.clear()
                    else:
                        device.uart_handle()
                tx.on_write = drop_init
                with self.assertRaisesRegex(RuntimeError, "initialization failed|timed out"):
                    host.switcher_mode(4, 1)
                self.assertFalse(host.connected)
                self.assertEqual(device.k210.mode, 1)
                self.assertEqual(events, ["load", "release"])

    def test_failed_release_cannot_be_bypassed_by_fe_retry(self):
        for board in BOARDS:
            with self.subTest(board=board):
                host, device, _, _, events = pair(board)
                host.mode = 4
                host.face_detect = SimpleNamespace(lock=False)
                device.k210.mode = 4
                def fail_release():
                    raise RuntimeError("deinit failed")
                device.face_detect = SimpleNamespace(__del__=fail_release)
                # The reset path has its own hardware handshake; here we check
                # that FE retries cannot hide the failure before recovery.
                host._wait_for_ai_init_locked = lambda: False
                with redirect_stdout(StringIO()):
                    with self.assertRaisesRegex(RuntimeError, "recovery failed"):
                        host.switcher_mode(4, 1)
                self.assertEqual(events, [])
                self.assertFalse(host.connected)


if __name__ == "__main__":
    unittest.main()

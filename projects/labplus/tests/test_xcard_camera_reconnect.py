"""Reconnection to an already powered XCard camera using both real protocol handlers."""
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from test_mode_protocol_end_to_end import pair, host_driver
from test_mode_initialization import load_camera
from test_xcard_face_interface import DRIVER, Clock, Wire, load_module


def fixed_command(action):
    frame = bytearray((0xaa, 0xbb, 1, 1, action, 0, 0, 0, 0, 0, 0, 0, 0))
    frame.append(sum(frame) & 255)
    return bytes(frame)


class ReconnectTests(unittest.TestCase):
    def test_repeated_handshakes_are_processed_in_each_active_mode(self):
        for mode in (1, 3, 5, 6, 7, 11, 17):
            with self.subTest(mode=mode):
                host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
                device.k210.mode = mode
                for action in (0, 1, 0, 1):
                    host_wire.write(fixed_command(action))
                replies = [frame[4] for frame in camera_wire.frames]
                self.assertEqual(replies, [0, 1, 0, 1])
                self.assertEqual(device.k210.mode, mode)

    def test_host_reconnect_requests_software_reset_without_power_cycle(self):
        for mode in (1, 3, 5, 6, 7, 11, 17):
            with self.subTest(mode=mode):
                host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
                events = []
                env = device.reset.__globals__
                def simulated_machine_reset():
                    events.append('software reset')
                    device.k210 = device.K210()
                env['machine'] = SimpleNamespace(reset=simulated_machine_reset)
                self.assertTrue(host.wait_for_ai_init())
                device.k210.mode = mode
                first_count = len(host_wire.frames)
                self.assertTrue(host.wait_for_ai_init())
                self.assertTrue(host.connected)
                self.assertEqual([f[4] for f in host_wire.frames[first_count:first_count + 3]],
                                 [0xff, 0, 1])
                self.assertEqual(events, ['software reset', 'software reset'])
                self.assertEqual(device.k210.mode, 1)
                # A main-controller reboot constructs a new host driver while
                # the same camera and physical UART remain powered.
                new_host = host_driver()
                new_host.uart = new_host._uart_device = host_wire
                device.k210.mode = mode
                self.assertTrue(new_host.wait_for_ai_init())
                self.assertTrue(new_host.connected)
                self.assertEqual(events, ['software reset'] * 3)
                self.assertEqual(device.k210.mode, 1)

    def test_delayed_or_lost_reset_reply_is_handled_without_rapid_reboots(self):
        for behavior, expected_resets, expect_success in (('delayed', 1, True),
                                                           ('fragmented', 1, True),
                                                           ('lost_once', 2, True),
                                                           ('lost_all', 6, False)):
            with self.subTest(behavior=behavior):
                host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
                state = {'ms': 0, 'resets': 0, 'pending': []}
                clock = host.wait_for_ai_init.__globals__['time']
                clock.ticks_ms = lambda: state['ms']
                clock.ticks_diff = lambda a, b: a - b
                def advance(ms):
                    state['ms'] += int(ms)
                    for due, frame in state['pending'][:]:
                        if due <= state['ms']:
                            host_wire.rx.extend(frame)
                            state['pending'].remove((due, frame))
                clock.sleep_ms = advance
                clock.sleep = lambda seconds: advance(seconds * 1000)
                original_write = camera_wire.write
                def delayed_write(frame):
                    data = bytes(frame)
                    if data[2:5] == bytes((1, 1, 0xff)):
                        state['resets'] += 1
                        if behavior == 'lost_all' or (behavior == 'lost_once' and state['resets'] == 1):
                            return len(data)
                        if behavior == 'fragmented':
                            state['pending'].append((state['ms'] + 150, data[:4]))
                            state['pending'].append((state['ms'] + 250, data[4:]))
                        else:
                            state['pending'].append((state['ms'] + 150, data))
                        return len(data)
                    return original_write(data)
                camera_wire.write = delayed_write
                device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xff)
                self.assertEqual(host.wait_for_ai_init(), expect_success)
                self.assertEqual(host.connected, expect_success)
                self.assertEqual(state['resets'], expected_resets)
                sent = [frame[4] for frame in host_wire.frames]
                self.assertEqual(sent.count(0xff), expected_resets)
                if expect_success:
                    self.assertIn(0, sent)
                    self.assertIn(1, sent)
                else:
                    self.assertEqual(host.last_error, 'camera reset timed out')
                    self.assertNotIn(0, sent)

    def test_ledong_recovers_lost_handshake_replies_without_another_reset(self):
        for action in (0, 1):
            with self.subTest(dropped_action=action):
                host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
                device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xff)
                original_write = camera_wire.write
                dropped = []
                def drop_first(frame):
                    data = bytes(frame)
                    if data[2:5] == bytes((1, 1, action)) and not dropped:
                        dropped.append(True)
                        return len(data)
                    return original_write(data)
                camera_wire.write = drop_first
                self.assertTrue(host.wait_for_ai_init())
                self.assertTrue(host.connected)
                self.assertEqual(dropped, [True])
                self.assertEqual(sum(frame[4] == 0xff for frame in host_wire.frames), 1)

    def test_ledong_ignores_reset_reply_received_before_this_reset_request(self):
        host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
        device.reset = lambda: None  # Every actual reset reply is lost.
        clock = host.wait_for_ai_init.__globals__['time']
        seen = []
        def first_sleep(ms):
            if not seen:
                seen.append(True)
                host_wire.rx.extend(bytes.fromhex('bb aa 01 01 ff 00 00 00 00 00 00 66'))
        clock.sleep_ms = first_sleep
        self.assertFalse(host.wait_for_ai_init())
        self.assertFalse(host.connected)
        self.assertEqual(host.last_error, 'camera reset timed out')
        self.assertEqual(sum(frame[4] == 0xff for frame in host_wire.frames), 6)
        self.assertFalse(any(frame[4] in (0, 1) for frame in host_wire.frames))

    def test_ledong_rejects_handshake_confirmation_before_first_step(self):
        host, device, host_wire, camera_wire, _ = pair('labplus_owl_xcard')
        device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xff)
        injected = []
        def receive():
            if host_wire.frames[-1][4] == 0:
                device.uart.read()
                if not injected:
                    injected.append(True)
                    device.AI_Uart_CMD(1, 1, 1)
            else:
                device.uart_handle()
        host_wire.on_write = receive
        self.assertFalse(host.wait_for_ai_init())
        self.assertFalse(host.connected)
        self.assertEqual(host.last_error, 'camera handshake timed out')
        self.assertEqual(injected, [True])
        self.assertFalse(any(frame[4] == 1 for frame in host_wire.frames))

    def test_xcard_recovers_lost_reset_and_handshake_replies(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_handshake_test', DRIVER / 'ai_camera.py')
        for dropped_action in (0xff, 0, 1):
            with self.subTest(dropped_action=dropped_action):
                device, _ = load_camera('labplus_owl_xcard')
                host_wire, camera_wire = Wire(), Wire()
                host_wire.peer, camera_wire.peer = camera_wire, host_wire
                device.uart = camera_wire
                del device._uart_read_pending
                host_wire.on_write = device.uart_handle
                device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xff)
                original_write = camera_wire.write
                dropped = []
                def drop_first(frame):
                    data = bytes(frame)
                    if data[2:5] == bytes((1, 1, dropped_action)) and not dropped:
                        dropped.append(True)
                        camera_wire.frames.append(data)
                        return len(data)
                    return original_write(data)
                camera_wire.write = drop_first
                host = driver.AICamera(uart=host_wire, clock=Clock())
                host.connect()
                for _ in range(120):
                    host.poll()
                    if host.state in ('ready', 'error'):
                        break
                self.assertEqual(host.state, 'ready', host.last_error)
                self.assertTrue(host.connected)
                self.assertEqual(dropped, [True])
                reset_count = sum(frame[3:5] == bytes((1, 0xff)) for frame in host_wire.frames)
                self.assertEqual(reset_count, 2 if dropped_action == 0xff else 1)

    def test_new_xcard_host_connects_to_camera_still_powered(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_restart_handshake_test', DRIVER / 'ai_camera.py')
        device, env = load_camera('labplus_owl_xcard')
        host_wire, camera_wire = Wire(), Wire()
        host_wire.peer, camera_wire.peer = camera_wire, host_wire
        device.uart = camera_wire
        del device._uart_read_pending
        host_wire.on_write = device.uart_handle
        resets = []
        def soft_reset():
            resets.append(True)
            device.k210 = device.K210()
        env['machine'] = SimpleNamespace(reset=soft_reset)
        for cycle in range(2):
            if cycle:
                device.k210.mode = 6
            host = driver.AICamera(uart=host_wire, clock=Clock())
            host.connect()
            for _ in range(120):
                host.poll()
                if host.state in ('ready', 'error'):
                    break
            self.assertEqual(host.state, 'ready', host.last_error)
            self.assertTrue(host.connected)
            self.assertEqual(device.k210.mode, 1)
        self.assertEqual(len(resets), 2)

    def test_xcard_recovers_when_stale_long_frame_blocks_reset_reply(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_partial_handshake_test', DRIVER / 'ai_camera.py')
        device, _ = load_camera('labplus_owl_xcard')
        host_wire, camera_wire = Wire(), Wire()
        host_wire.peer, camera_wire.peer = camera_wire, host_wire
        device.uart = camera_wire
        del device._uart_read_pending
        host_wire.on_write = device.uart_handle
        device.reset = lambda: device.AI_Uart_CMD(1, 1, 0xff)
        host = driver.AICamera(uart=host_wire, clock=Clock())
        host.connect()
        host_wire.data.extend(b'\xbb\xaa\x03' + bytes(17) + b'\xff')
        for _ in range(120):
            host.poll()
            if host.state in ('ready', 'error'):
                break
        self.assertEqual(host.state, 'ready', host.last_error)
        self.assertTrue(host.connected)
        self.assertGreaterEqual(sum(frame[3:5] == bytes((1, 0xff)) for frame in host_wire.frames), 2)


if __name__ == '__main__':
    unittest.main()

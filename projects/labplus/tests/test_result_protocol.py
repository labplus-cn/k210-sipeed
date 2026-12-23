"""Camera/host regression tests for recognition result handling."""
from types import SimpleNamespace
import unittest

from test_mode_protocol_end_to_end import pair


BOARDS = ("labplus_owl_2024", "labplus_owl_xcard")


class ResultProtocolTests(unittest.TestCase):
    def test_variable_frame_checksum(self):
        host, camera, _, dev_uart, _ = pair(BOARDS[0])
        camera.AI_Uart_CMD_String(cmd=8, cmd_type=3, str_buf="[1, 'ok']")
        frame = bytearray(dev_uart.frames[-1])
        self.assertEqual(frame[2], 3)
        frame[21] ^= 1
        host._uart_device.rx.clear()
        host._uart_device.rx.extend(frame)
        self.assertIsNone(host._read_uart_packet())

    def test_legacy_variable_frame_still_received(self):
        host, camera, _, _ , _ = pair("labplus_owl_gansu")
        host.mode = 8
        host.qrcode = SimpleNamespace(id=None, info=None)
        camera.AI_Uart_CMD_String(cmd=8, cmd_type=3, str_buf="[1, 'ok']")
        host._dispatch_uart_packet(host._read_uart_packet())
        self.assertEqual((host.qrcode.id, host.qrcode.info), (1, 'ok'))

    def test_no_line_clears_statistics(self):
        for board in ('labplus_owl_2024',):
            with self.subTest(board=board):
                host, camera, _, dev_uart, _ = pair(board)
                host.mode = 13
                host.color_statistics = SimpleNamespace(row_data1=[1]*5, row_data2=[1]*5,
                    row_data3=[1]*5, line_get_regression_data=[1]*8)
                camera._send_color_statistics(tuple([0]*15 + [None]))
                host._dispatch_uart_packet(dev_uart.frames[-1])
                self.assertEqual(host.color_statistics.row_data1, [None]*5)
                self.assertEqual(host.color_statistics.line_get_regression_data, [None]*8)

    def test_xcard_reports_statistics_mode_unavailable(self):
        _, camera, _, dev_uart, _ = pair('labplus_owl_xcard')
        camera._process_uart_frame([0xAA, 0xBB, 1, 13, 1] + [0] * 9)
        self.assertTrue(any(frame[3:6] == bytes((1, 0xFB, 13)) for frame in dev_uart.frames))

    def test_legacy_literal_is_data_not_code(self):
        host, _, _, _, _ = pair(BOARDS[0])
        parse = host._parse_result_list
        self.assertEqual(parse(repr([None, "a'b\\c\n中文"])), [None, "a'b\\c\n中文"])
        self.assertEqual(parse("[-1, 0, 42]"), [-1, 0, 42])
        with self.assertRaises(ValueError):
            parse("[__import__('os'), 'x']")

    def test_long_qrcode_round_trip(self):
        for board in ('labplus_owl_2024',):
            with self.subTest(board=board):
                host, camera, _, dev_uart, _ = pair(board)
                host.mode = 8
                host.qrcode = SimpleNamespace(id=99, info='old')
                text = '中文\\\'"' * 150
                dev_uart.on_write = lambda: host._dispatch_uart_packet(host._read_uart_packet())
                camera._send_qrcode_result(3, text)
                self.assertEqual((host.qrcode.id, host.qrcode.info), (3, text))

    def test_missing_chunk_never_returns_partial_result(self):
        host, camera, _, dev_uart, _ = pair(BOARDS[0])
        host.mode = 8
        host.qrcode = SimpleNamespace(id=99, info='old')
        camera._send_qrcode_result(None, 'x' * 700)
        host._dispatch_uart_packet(dev_uart.frames[0])
        host._dispatch_uart_packet(dev_uart.frames[2])
        self.assertEqual((host.qrcode.id, host.qrcode.info), (None, None))

    def test_oversized_qrcode_returns_empty_and_error(self):
        host, camera, _, dev_uart, _ = pair(BOARDS[0])
        host.mode = 8
        host.qrcode = SimpleNamespace(id=99, info='old')
        with self.assertRaises(ValueError):
            camera._send_qrcode_result(None, 'x' * 4097)
        host._dispatch_uart_packet(dev_uart.frames[-1])
        self.assertEqual((host.qrcode.id, host.qrcode.info), (None, None))

    def test_invalid_chunk_discards_old_result(self):
        host, camera, _, dev_uart, _ = pair(BOARDS[0])
        host.mode = 8
        host.qrcode = SimpleNamespace(id=1, info='old')
        camera._send_qrcode_result(None, 'x' * 500)
        frame = bytearray(dev_uart.frames[0])
        frame[21] ^= 1
        host._dispatch_uart_packet(frame)
        self.assertEqual((host.qrcode.id, host.qrcode.info), (None, None))


if __name__ == '__main__':
    unittest.main()

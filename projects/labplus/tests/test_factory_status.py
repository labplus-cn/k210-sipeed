"""Factory status must come from an actual camera reply."""
import unittest
from unittest.mock import patch
from test_mode_protocol_end_to_end import pair


class FactoryStatusTests(unittest.TestCase):
    def test_factory_init_waits_for_status(self):
        for board in ('labplus_owl_2024', 'labplus_owl_xcard', 'labplus_owl_gansu'):
            with self.subTest(board=board):
                host, device, tx, _, _ = pair(board)
                device.sd_test = lambda: True
                def exchange():
                    device.uart_handle()
                    frame = tx.frames[-1]
                    if frame[3:6] == bytes((1, 0xfc, 99)):
                        device.AI_Uart_CMD_String(99, 1, [1, 0, 1], str_buf="['sn123']")
                tx.on_write = exchange
                host.tf_status = 0
                host.tf_sn = ''
                self.assertTrue(host.factory_init())
                self.assertEqual((host.tf_status, host.tf_sn, host.a_status), (1, 'sn123', 1))

    def test_fixed_factory_frame(self):
        host, device, _, dev_tx, _ = pair('labplus_owl_gansu')
        host.mode = 99
        host.tf_status = None
        device.AI_Uart_CMD(1, 99, 1, [1, 0, 1])
        host._dispatch_uart_packet(dev_tx.frames[-1])
        self.assertEqual(host.tf_status, 1)

    def test_status_arrives_before_confirmation(self):
        host, device, tx, _, _ = pair('labplus_owl_2024')
        device.sd_test = lambda: True
        def exchange():
            device.uart_handle()
            if tx.frames[-1][3:6] == bytes((1, 99, 1)):
                device.AI_Uart_CMD_String(99, 1, [0, 0, 1], str_buf="['early']")
        tx.on_write = exchange
        self.assertTrue(host.factory_init())
        self.assertEqual((host.tf_status, host.tf_sn), (1, 'early'))

    def test_factory_init_fails_without_status_and_sn_reply(self):
        host, device, _, _, _ = pair('labplus_owl_xcard')
        device.sd_test = lambda: True
        with self.assertRaisesRegex(RuntimeError, 'factory status and SN reply timed out'):
            host.factory_init()
        self.assertEqual(host.last_error, 'factory status and SN reply timed out')

    def test_timeout_does_not_report_absent_card(self):
        host, _, _, _, _ = pair('labplus_owl_gansu')
        host.tf_status = None
        self.assertFalse(host._wait_factory_status())
        self.assertIsNone(host.tf_status)

    def test_sn_read_and_write_use_flash_file_without_root_listing(self):
        _, device, _, _, _ = pair('labplus_owl_xcard')
        files = {}

        class MemoryFile:
            def __init__(self, path, mode):
                self.path = path
                self.mode = mode
                if mode == 'r' and path not in files:
                    raise OSError('file not found')
                self.value = files.get(path, '')

            def __enter__(self):
                return self

            def __exit__(self, *_):
                if self.mode == 'w':
                    files[self.path] = self.value

            def write(self, value):
                self.value += value

            def readline(self):
                return self.value.split('\n', 1)[0] + '\n'

        def open_file(path, mode='r'):
            self.assertEqual(path, '/flash/_sn.txt')
            return MemoryFile(path, mode)

        with patch.dict(device.sn_read.__func__.__globals__, {'open': open_file}):
            self.assertEqual(device.sn_read(), '')
            self.assertEqual(device.sn_write('xcard-001'), 'xcard-001')
            self.assertEqual(device.sn_read(), 'xcard-001')

"""Check XCard host face-source frames against the K210 command handler."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_mode_initialization import PROJECT, load_camera

DRIVER = PROJECT.parents[2] / 'x_card/x_card/components/x_card_mp_port'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Wire:
    def __init__(self):
        self.data = bytearray()
        self.frames = []
        self.peer = None
        self.on_write = None

    def write(self, data):
        data = bytes(data)
        self.frames.append(data)
        self.peer.data.extend(data)
        if self.on_write:
            self.on_write()
        return len(data)

    def any(self):
        return len(self.data)

    def read(self, size=None):
        size = len(self.data) if size is None else size
        data = bytes(self.data[:size])
        del self.data[:size]
        return data


class Clock:
    def __init__(self):
        self.now = 0

    def ticks_ms(self):
        self.now += 250
        return self.now

    def ticks_diff(self, a, b):
        return a - b


class FaceInterfaceTests(unittest.TestCase):
    def test_workspace_source_and_result_frames(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_test', DRIVER / 'ai_camera.py')
        for workspace in (driver.OFFLINE, driver.ONLINE):
            for source in (driver.FACE_DATA_USER, driver.FACE_DATA_BUILTIN):
                with self.subTest(workspace=workspace, source=source):
                    camera, env = load_camera('labplus_owl_xcard')
                    selected = []
                    def face(**kwargs):
                        selected.append(kwargs)
                        return SimpleNamespace(face_source=kwargs['face_source'])
                    env['Face_recognization'] = face
                    host_wire, camera_wire = Wire(), Wire()
                    host_wire.peer, camera_wire.peer = camera_wire, host_wire
                    camera.uart = camera_wire
                    del camera._uart_read_pending
                    host_wire.on_write = camera.uart_handle
                    host = driver.AICamera(uart=host_wire, clock=Clock())
                    host.state, host.connected = 'ready', True
                    host.set_mode(driver.FACE_RECOGNIZE, workspace=workspace, face_source=source)
                    for _ in range(100):
                        host.poll()
                        if host.state in ('ready', 'error'):
                            break
                    self.assertEqual(host.state, 'ready', host.last_error)
                    self.assertEqual(selected[-1]['face_source'], source)
                    suffix = 'offline' if workspace == driver.OFFLINE else 'creative'
                    self.assertEqual(selected[-1]['record_path'], '/flash/xcard_face_' + suffix + '.txt')
                    init = next(frame for frame in host_wire.frames if frame[3:5] == bytes((5, 1)))
                    self.assertEqual(init[10:13], bytes((0xc7, workspace, source)))
                    for payload, expected in (([0, 255, 0, 255], {'status': 0, 'id': None, 'score': None, 'source': None}),
                                              ([1, 65, 0, 255], {'status': 1, 'id': None, 'score': .65, 'source': None}),
                                              ([2, 1, 88, source], {'status': 2, 'id': 1, 'score': .88, 'source': source})):
                        camera.AI_Uart_CMD(1, 5, 3, payload)
                        frame = host_wire.read()
                        self.assertEqual(host._decode_result(frame), expected)
                    if source == driver.FACE_DATA_BUILTIN:
                        with self.assertRaises(RuntimeError):
                            host.add_face()


if __name__ == '__main__':
    unittest.main()

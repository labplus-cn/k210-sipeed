"""Check saved workspace data when identifier queries or notifications are lost."""
import sys
import unittest
from unittest.mock import patch

from test_mode_initialization import load_camera
import test_xcard_classifier_atomic
from test_xcard_face_interface import DRIVER, Clock, Wire, load_module


class ClassifierUartLossTests(unittest.TestCase):
    def test_continuous_old_results_retry_and_status_timeout(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_continuous_test', DRIVER / 'ai_camera.py')
        for workspace, workspace_id, other in (('creative', driver.ONLINE, 'offline'),
                                                ('offline', driver.OFFLINE, 'creative')):
            for outcome in ('recover', 'timeout'):
                with self.subTest(workspace=workspace, outcome=outcome):
                    storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                    storage.setUp()
                    try:
                        storage.save(workspace, 'old')
                        storage.save(other, 'other')
                        other_before = storage.snapshot(other)
                        obj = storage.obj(workspace)
                        camera, _ = load_camera('labplus_owl_xcard')
                        camera.k210.mode, camera.slc = driver.SELF_LEARNING, obj
                        host_wire, camera_wire = Wire(), Wire()
                        host_wire.peer, camera_wire.peer = camera_wire, host_wire
                        camera.uart = camera_wire
                        del camera._uart_read_pending
                        host = driver.AICamera(uart=host_wire, clock=Clock())
                        host.state, host.connected, host.mode = 'ready', True, driver.SELF_LEARNING
                        host._workspace, host._training_status_supported = workspace_id, True

                        # Lose the first start and first two status requests while
                        # old recognition results continuously arrive.
                        host_wire.on_write = lambda: camera_wire.read()
                        host.add_class_images()
                        drops = [2]
                        def handle_with_loss():
                            if camera_wire.data[3:5] == bytes((6, 6)) and drops[0]:
                                drops[0] -= 1
                                camera_wire.read()
                            else:
                                camera.uart_handle()
                        host_wire.on_write = handle_with_loss
                        def old_results():
                            for _ in range(4):
                                camera.AI_Uart_CMD(1, 6, 3, [0, 20])
                        for _ in range(80):
                            old_results()
                            host.poll()
                            if obj.flag_add_class:
                                break
                        self.assertEqual(drops[0], 0)
                        self.assertEqual(obj.flag_add_class, 1)
                        self.assertTrue(host._training_active)
                        self.assertIsNone(host.classifier_saved)
                        self.assertEqual(storage.load(workspace), 'old')

                        # A responsive camera can remain in data collection for
                        # longer than the status timeout without a false timeout.
                        started = host._clock.now
                        for _ in range(650):
                            old_results()
                            host.poll()
                            self.assertEqual(host.state, 'ready', host.last_error)
                            self.assertIsNone(host.classifier_saved)
                        self.assertGreater(host._clock.now - started, 120000)

                        obj.flag_add_class = 0
                        obj.classifier.value = 'new'
                        obj.flag_train = 1
                        camera._train_classifier()
                        # Drop the unsolicited success notification and queued replies.
                        host_wire.data.clear()
                        host._parser.clear()
                        if outcome == 'timeout':
                            host_wire.on_write = lambda: camera_wire.read()
                            host._clock.now += 120001
                        else:
                            drops[0] = 2
                        for _ in range(80):
                            old_results()
                            host.poll()
                            if host.state == 'error' or host.classifier_saved:
                                break
                        if outcome == 'recover':
                            self.assertEqual(drops[0], 0)
                            self.assertIs(host.classifier_saved, True)
                        else:
                            self.assertEqual(host.state, 'error')
                            self.assertIn('save status unknown', host.last_error)
                            self.assertIsNone(host.classifier_saved)
                        self.assertEqual(storage.load(workspace), 'new')
                        self.assertEqual(storage.load(other), 'other')
                        self.assertEqual(storage.snapshot(other), other_before)
                        obj.__del__()
                    finally:
                        storage.doCleanups()

    def test_retraining_and_workspace_switch_reject_old_success(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_switch_test', DRIVER / 'ai_camera.py')
        storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
        storage.setUp()
        try:
            storage.save('offline', 'offline-old')
            storage.save('creative', 'online-old')
            camera, env = load_camera('labplus_owl_xcard')
            env['lcd'] = camera.lcd
            def model(**kwargs):
                name = 'offline' if kwargs['storage_path'].endswith('offline.classifier') else 'creative'
                obj = storage.obj(name)
                obj.load_classifier(obj.storage_path)
                return obj
            env['Self_learning_classifier'] = model
            host_wire, camera_wire = Wire(), Wire()
            host_wire.peer, camera_wire.peer = camera_wire, host_wire
            camera.uart = camera_wire
            del camera._uart_read_pending
            host_wire.on_write = camera.uart_handle
            host = driver.AICamera(uart=host_wire, clock=Clock())
            host.state, host.connected = 'ready', True

            def switch(workspace):
                host.set_mode(driver.SELF_LEARNING, workspace=workspace)
                for _ in range(100):
                    host.poll()
                    if host.state in ('ready', 'error'):
                        break
                self.assertEqual(host.state, 'ready', host.last_error)

            def save(value, stale_id=None):
                host.add_class_images()
                current_id = list(host._training_id)
                if stale_id is not None:
                    self.assertNotEqual(stale_id, current_id)
                    camera.AI_Uart_CMD(1, 6, 6, [2] + stale_id)
                    for _ in range(6):
                        host.poll()
                    self.assertIsNone(host.classifier_saved)
                    self.assertTrue(host._training_active)
                camera.slc.flag_add_class = 0
                camera.slc.classifier.value = value
                camera.slc.flag_train = 1
                camera._train_classifier()
                for _ in range(30):
                    host.poll()
                    if host.classifier_saved:
                        break
                self.assertIs(host.classifier_saved, True)
                return current_id

            switch(driver.OFFLINE)
            self.assertEqual(camera.slc.classifier.value, 'offline-old')
            first = save('offline-new')
            second = save('offline-newer', first)
            self.assertEqual(storage.load('offline'), 'offline-newer')
            self.assertEqual(storage.load('creative'), 'online-old')
            switch(driver.ONLINE)
            self.assertEqual(camera.slc.classifier.value, 'online-old')
            save('online-new', second)
            self.assertEqual(storage.load('offline'), 'offline-newer')
            self.assertEqual(storage.load('creative'), 'online-new')
            switch(driver.OFFLINE)
            self.assertEqual(camera.slc.classifier.value, 'offline-newer')
        finally:
            storage.doCleanups()

    def test_retries_recover_completion_without_touching_other_workspace(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_retry_test', DRIVER / 'ai_camera.py')
        for workspace, workspace_id, other in (('creative', driver.ONLINE, 'offline'),
                                                ('offline', driver.OFFLINE, 'creative')):
            with self.subTest(workspace=workspace):
                storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                storage.setUp()
                try:
                    storage.save(workspace, 'old')
                    storage.save(other, 'other')
                    other_before = storage.snapshot(other)
                    obj = storage.obj(workspace)
                    camera, _ = load_camera('labplus_owl_xcard')
                    camera.k210.mode, camera.slc = driver.SELF_LEARNING, obj
                    host_wire, camera_wire = Wire(), Wire()
                    host_wire.peer, camera_wire.peer = camera_wire, host_wire
                    camera.uart = camera_wire
                    del camera._uart_read_pending
                    host = driver.AICamera(uart=host_wire, clock=Clock())
                    host.state, host.connected, host.mode = 'ready', True, driver.SELF_LEARNING
                    host._workspace, host._training_status_supported = workspace_id, True

                    # The initial request disappears. A status query discovers this
                    # and resends the same request without starting twice.
                    host_wire.on_write = lambda: camera_wire.read()
                    host.add_class_images()
                    host_wire.on_write = camera.uart_handle
                    for _ in range(20):
                        host.poll()
                        if obj.flag_add_class:
                            break
                    self.assertEqual(obj.flag_add_class, 1)
                    self.assertEqual(camera.k210.slc_transaction_status, 1)
                    self.assertEqual(storage.load(workspace), 'old')

                    # A stale success reply and a legacy notification cannot confirm
                    # the current transaction while it is still collecting samples.
                    stale = list(host._training_id)
                    stale[1] ^= 1
                    camera.AI_Uart_CMD(1, 6, 6, [2] + stale)
                    wrong_workspace = list(host._training_id)
                    wrong_workspace[0] = driver.OFFLINE if workspace_id == driver.ONLINE else driver.ONLINE
                    camera.AI_Uart_CMD(1, 6, 6, [2] + wrong_workspace)
                    camera.AI_Uart_CMD(1, 6, 4, [1])
                    for _ in range(5):
                        host.poll()
                    self.assertIsNone(host.classifier_saved)
                    self.assertTrue(host._training_active)

                    obj.flag_add_class = 0
                    obj.classifier.value = 'new'
                    obj.flag_train = 1
                    camera._train_classifier()
                    self.assertEqual(camera.k210.slc_transaction_status, 2)
                    start_frame = next(frame for frame in host_wire.frames if frame[3:5] == bytes((6, 2)))
                    host_wire.write(start_frame)
                    self.assertTrue(obj.trained)
                    self.assertEqual(camera.k210.slc_transaction_status, 2)
                    # Drop the success notification and two status requests.
                    host_wire.read()
                    drops = [2]
                    def drop_queries():
                        if camera_wire.data[3:5] == bytes((6, 6)) and drops[0]:
                            camera_wire.read()
                            drops[0] -= 1
                        else:
                            camera.uart_handle()
                    host_wire.on_write = drop_queries
                    for _ in range(40):
                        host.poll()
                        if host.classifier_saved:
                            break
                    self.assertEqual(drops[0], 0)
                    self.assertIs(host.classifier_saved, True)
                    host.recognize()
                    self.assertEqual(storage.load(workspace), 'new')
                    self.assertEqual(storage.load(other), 'other')
                    self.assertEqual(storage.snapshot(other), other_before)
                    obj.__del__()
                finally:
                    storage.doCleanups()

    def test_query_timeout_and_lost_completion_preserve_both_workspaces(self):
        protocol = load_module('ai_camera_protocol', DRIVER / 'ai_camera_protocol.py')
        with patch.dict(sys.modules, {'ai_camera_protocol': protocol}):
            driver = load_module('xcard_host_loss_test', DRIVER / 'ai_camera.py')
        for workspace, workspace_id, other in (('creative', driver.ONLINE, 'offline'),
                                                ('offline', driver.OFFLINE, 'creative')):
            for method in ('sn_read', 'mac_read'):
                for ack_delivery in ('complete', 'lost', 'partial'):
                    with self.subTest(workspace=workspace, method=method, ack_delivery=ack_delivery):
                        storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                        storage.setUp()
                        try:
                            storage.save(workspace, 'old')
                            storage.save(other, 'other')
                            other_before = storage.snapshot(other)
                            obj = storage.obj(workspace)
                            camera, _ = load_camera('labplus_owl_xcard')
                            camera.k210.mode = driver.SELF_LEARNING
                            camera.slc = obj
                            host_wire, camera_wire = Wire(), Wire()
                            host_wire.peer, camera_wire.peer = camera_wire, host_wire
                            camera.uart = camera_wire
                            del camera._uart_read_pending
                            host_wire.on_write = camera.uart_handle
                            host = driver.AICamera(uart=host_wire, clock=Clock())
                            host.state, host.connected, host.mode = 'ready', True, driver.SELF_LEARNING
                            host._workspace = workspace_id
                            host.add_class_images()
                            self.assertEqual(obj.flag_add_class, 1)

                            # Drop identifier requests to simulate a query timeout.
                            host_wire.on_write = lambda: camera_wire.read()
                            getattr(host, method)(timeout_ms=2000)
                            host.poll()
                            obj.classifier.value = 'new'
                            obj.flag_train = 1
                            obj.train()
                            self.assertTrue(obj.trained)
                            # This is the completion frame emitted after train() returns.
                            camera.AI_Uart_CMD(1, driver.SELF_LEARNING, 4, [1])
                            if ack_delivery != 'complete':
                                frame = host_wire.read()
                                if ack_delivery == 'partial':
                                    host_wire.data.extend(frame[:6])
                            for _ in range(20):
                                host.poll()
                                if host.state == 'ready':
                                    break
                            self.assertIn('timed out', host.last_error)
                            host.poll()
                            self.assertIs(host.classifier_saved, True if ack_delivery == 'complete' else None)
                            self.assertEqual(host._training_active, ack_delivery != 'complete')
                            if ack_delivery != 'complete':
                                with self.assertRaisesRegex(RuntimeError, 'wait for classifier'):
                                    host.recognize()
                            self.assertEqual(storage.load(workspace), 'new')
                            self.assertEqual(storage.load(other), 'other')
                            self.assertEqual(storage.snapshot(other), other_before)
                            obj.__del__()
                        finally:
                            storage.doCleanups()


if __name__ == '__main__':
    unittest.main()

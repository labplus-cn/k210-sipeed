"""Report where a classifier training or save error occurred."""
import itertools
import unittest

from test_mode_initialization import load_camera
import test_xcard_classifier_atomic


class ClassifierErrorStageTests(unittest.TestCase):
    def test_train_and_save_failures_report_the_stage_and_preserve_other_workspace(self):
        stages = ('train', 'select slot', 'write classifier', 'checksum classifier',
                  'load classifier', 'write metadata', 'verify metadata', 'success display')
        workspaces = (('creative', 'offline', 2), ('offline', 'creative', 1))
        for stage, (workspace, other, workspace_id) in itertools.product(stages, workspaces):
            with self.subTest(stage=stage, workspace=workspace):
                storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                storage.setUp()
                try:
                    storage.save(other, 'other-data')
                    before = storage.snapshot(other)
                    obj = storage.obj(workspace)
                    camera, env = load_camera('labplus_owl_xcard')
                    camera.slc = obj
                    camera.k210.mode = env['SELF_LEARNING_CLASSIFIER_MODE']
                    camera.k210.slc_transaction = (workspace_id, 1, 2, 3)
                    def fail(*args, **kwargs):
                        raise OSError(5, 'EIO')
                    if stage == 'train':
                        obj.classifier.train = fail
                    elif stage == 'select slot':
                        obj._workspace_save_slot = fail
                    elif stage == 'write classifier':
                        obj.classifier.save = fail
                    elif stage == 'checksum classifier':
                        obj._file_checksum = fail
                    elif stage == 'load classifier':
                        obj.kpu.classifier.load = fail
                    elif stage == 'write metadata':
                        original_open = obj._save_workspace_classifier.__globals__['open']
                        def broken_open(name, mode='r'):
                            if name.endswith('.meta') and mode == 'w':
                                fail()
                            return original_open(name, mode)
                        obj._save_workspace_classifier.__globals__['open'] = broken_open
                    elif stage == 'verify metadata':
                        obj._workspace_records = lambda name: []
                    else:
                        obj.sensor.snapshot = fail
                    with self.assertRaises(Exception) as raised:
                        camera._train_classifier()
                    self.assertEqual(camera.k210.slc_transaction_status, 3)
                    self.assertEqual(camera._last_slc_error_stage, stage)
                    sent = []
                    camera._send_uart_error = lambda mode, nonce, text: sent.append(text)
                    camera._send_runtime_uart_error(camera.k210.mode, raised.exception)
                    self.assertTrue(sent[0].startswith('SLC ' + stage + ': '), sent)
                    self.assertIsNone(camera._last_slc_error_stage)
                    self.assertEqual(storage.snapshot(other), before)
                    obj.__del__()
                finally:
                    storage.doCleanups()

    def test_success_notifies_and_saves_only_selected_workspace(self):
        for workspace, other, workspace_id in (('creative', 'offline', 2),
                                                ('offline', 'creative', 1)):
            with self.subTest(workspace=workspace):
                storage = test_xcard_classifier_atomic.WorkspaceStorageTests('runTest')
                storage.setUp()
                try:
                    storage.save(workspace, 'old')
                    storage.save(other, 'other')
                    before = storage.snapshot(other)
                    obj = storage.obj(workspace)
                    obj.classifier.value = 'new'
                    obj.flag_train = 1
                    camera, env = load_camera('labplus_owl_xcard')
                    camera.slc = obj
                    camera.k210.mode = env['SELF_LEARNING_CLASSIFIER_MODE']
                    camera.k210.slc_transaction = (workspace_id, 1, 2, 3)
                    notifications = []
                    camera.AI_Uart_CMD = lambda *args: notifications.append(args)
                    camera._train_classifier()
                    self.assertTrue(obj.trained)
                    self.assertIsNone(obj._operation_stage)
                    self.assertEqual(camera.k210.slc_transaction_status, 2)
                    self.assertEqual(notifications, [(1, 6, 4, [1])])
                    self.assertEqual(storage.load(workspace), 'new')
                    self.assertEqual(storage.snapshot(other), before)
                    obj.__del__()
                finally:
                    storage.doCleanups()


if __name__ == '__main__':
    unittest.main()

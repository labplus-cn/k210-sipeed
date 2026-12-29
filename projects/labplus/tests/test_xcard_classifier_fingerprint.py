"""Check that the camera fingerprint helper only reads classifier files."""
import ast
import hashlib
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from contextlib import redirect_stdout


class FingerprintExampleTests(unittest.TestCase):
    def test_both_workspaces_are_reported_without_writes(self):
        path = Path(__file__).resolve().parents[1] / 'examples/xcard_classifier_fingerprint.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'report')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = {'xcard_slc_creative.classifier.0': b'online',
                      'xcard_slc_offline.classifier.1.meta': b'offline',
                      'unrelated.txt': b'unchanged'}
            for name, data in inputs.items():
                (root / name).write_bytes(data)
            def open_file(name, mode):
                self.assertEqual(mode, 'rb')
                self.assertTrue(name.startswith('/flash/'))
                return (root / name[7:]).open(mode)
            env = {'os': SimpleNamespace(listdir=lambda _: list(inputs)),
                   'uhashlib': hashlib,
                   'ubinascii': SimpleNamespace(hexlify=lambda data: data.hex().encode()),
                   'open': open_file}
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), env)
            output = StringIO()
            with redirect_stdout(output):
                env['report']('xcard_slc_creative.classifier')
                env['report']('xcard_slc_offline.classifier')
            for name in list(inputs)[:2]:
                self.assertIn(name, output.getvalue())
                self.assertIn(hashlib.sha256(inputs[name]).hexdigest(), output.getvalue())
            self.assertNotIn('unrelated.txt', output.getvalue())
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, inputs)


if __name__ == '__main__':
    unittest.main()

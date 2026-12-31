"""Map the firmware's /flash record store to a host test directory."""
import importlib.util
import io
import os
from pathlib import Path
from types import SimpleNamespace

PROJECT = Path(__file__).resolve().parents[1]


def mapped_store(directory):
    source = PROJECT / 'builtin_py/labplus_owl_xcard/xcard_record_store.py'
    spec = importlib.util.spec_from_file_location('xcard_record_store', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def path(value):
        name = str(value)
        return os.path.join(directory, name.rsplit('/', 1)[-1]) if name.startswith('/flash/') else name
    module.open = lambda p, *args, **kwargs: io.open(path(p), *args, **kwargs)
    module.os = SimpleNamespace(stat=lambda p: os.stat(path(p)),
                                rename=lambda src, dst: os.rename(path(src), path(dst)),
                                remove=lambda p: os.remove(path(p)))
    return module

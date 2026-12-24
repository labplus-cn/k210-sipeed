"""K210 REPL test fixture. Call status/prepare/cleanup explicitly."""
import os
import ubinascii

MARKER = b'XCARD_TEST_OCCUPIED_SLOT_V1\n'
SLOTS = 16


def base(workspace):
    if workspace not in ('offline', 'creative'):
        raise ValueError('workspace must be offline or creative')
    return '/flash/xcard_slc_' + workspace + '.classifier'


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError as error:
        if error.args and error.args[0] == 2:
            return False
        raise


def fingerprint(path):
    size, crc = 0, 0
    with open(path, 'rb') as source:
        while True:
            block = source.read(512)
            if not block:
                break
            size += len(block)
            crc = ubinascii.crc32(block, crc)
    return size, crc & 0xffffffff


def status(workspace):
    name = base(workspace)
    paths = [name]
    for slot in range(SLOTS):
        data = name + '.' + str(slot)
        paths.extend((data, data + '.meta'))
    for path in paths:
        if exists(path):
            size, crc = fingerprint(path)
            print(path, 'bytes=', size, 'CRC32=%08x' % crc)


def is_marker(path):
    with open(path, 'rb') as source:
        return source.read(len(MARKER) + 1) == MARKER


def prepare(workspace, keep_slot=None):
    name = base(workspace)
    if exists(name):
        raise OSError('target workspace contains legacy data')
    if keep_slot is not None:
        if type(keep_slot) is not int or not 0 <= keep_slot < SLOTS:
            raise ValueError('invalid keep_slot')
        from self_learning_classifier import Self_learning_classifier
        import KPU
        import gc
        class Inspector:
            WORKSPACE_SLOTS = SLOTS
            _classifier_exists = staticmethod(exists)
            _file_checksum = staticmethod(fingerprint)
        records = Self_learning_classifier._workspace_records(Inspector(), name)
        if len(records) != 1 or records[0][1] != keep_slot:
            raise ValueError('expected exactly one valid record at keep_slot')
        model = KPU.load(0x850000)
        try:
            candidate, classes, samples = KPU.classifier.load(model, records[0][2])
            try:
                if not 2 <= classes <= 255 or samples < 1:
                    raise ValueError('invalid classifier parameters')
            finally:
                del candidate
                gc.collect()
        finally:
            KPU.deinit(model)
    # Check all paths before writing, allowing a retry after a partial setup.
    for slot in range(SLOTS):
        if slot == keep_slot:
            continue
        path = name + '.' + str(slot)
        if exists(path + '.meta') or (exists(path) and not is_marker(path)):
            raise OSError('target workspace contains existing data: ' + path)
    for slot in range(SLOTS):
        if slot == keep_slot:
            continue
        path = name + '.' + str(slot)
        if not exists(path):
            with open(path, 'wb') as target:
                target.write(MARKER)
                target.flush()
            if not is_marker(path):
                raise OSError('test marker verification failed: ' + path)
    print('Prepared', workspace, 'with', SLOTS, 'test slots')


def cleanup(workspace):
    name = base(workspace)
    for slot in range(SLOTS):
        path = name + '.' + str(slot)
        if exists(path) and not exists(path + '.meta') and is_marker(path):
            os.remove(path)
            print('Removed', path)

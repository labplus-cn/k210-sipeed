"""K210 自学习工作区备份工具。在摄像头应用停止后从 REPL 手动调用。"""
import os
import ubinascii
import uhashlib

FLASH_DIR = '/flash'
SD_DIR = '/sd'
SLOTS = 16
BASES = {'online': 'xcard_slc_creative.classifier',
         'offline': 'xcard_slc_offline.classifier'}


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError as error:
        if error.args and error.args[0] == 2:
            return False
        raise


def _base(workspace):
    if workspace not in BASES:
        raise ValueError('workspace must be online or offline')
    return BASES[workspace]


def _names(workspace):
    base = _base(workspace)
    allowed = [base]
    for slot in range(SLOTS):
        data = base + '.' + str(slot)
        allowed.extend((data, data + '.meta'))
    found = []
    for name in os.listdir(FLASH_DIR):
        if name == base or name.startswith(base + '.'):
            if name not in allowed:
                raise ValueError('unrecognized workspace file: ' + name)
            found.append(name)
    found.sort()
    return found


def _directory(workspace, label):
    _base(workspace)
    if (not isinstance(label, str) or not 1 <= len(label) <= 32 or
            any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in label)):
        raise ValueError('label must contain 1..32 letters, digits, _ or -')
    if SD_DIR == '/sd' and 'sd' not in os.listdir('/'):
        raise OSError('SD card is not mounted at /sd')
    if not _exists(SD_DIR):
        raise OSError('SD directory is missing')
    return SD_DIR + '/xcard_slc_' + workspace + '_' + label


def _fingerprint(path):
    digest = uhashlib.sha256()
    size = 0
    with open(path, 'rb') as source:
        while True:
            chunk = source.read(512)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
    return size, ubinascii.hexlify(digest.digest()).decode()


def _copy(source, target):
    with open(source, 'rb') as src:
        with open(target, 'wb') as dst:
            while True:
                chunk = src.read(512)
                if not chunk:
                    break
                written = dst.write(chunk)
                if written is not None and written != len(chunk):
                    raise OSError('incomplete write: ' + target)


def _manifest(directory, workspace, allow_empty=False):
    base = _base(workspace)
    allowed = [base]
    for slot in range(SLOTS):
        data = base + '.' + str(slot)
        allowed.extend((data, data + '.meta'))
    entries = {}
    manifest_hash = uhashlib.sha256()
    complete = False
    with open(directory + '/manifest.txt', 'r') as source:
        if source.readline().strip() != 'XCARDSLC1 ' + workspace:
            raise ValueError('invalid workspace manifest')
        for line in source:
            parts = line.strip().split()
            if parts and parts[0] == 'END':
                if (len(parts) != 3 or parts[1] != str(len(entries)) or
                        parts[2] != ubinascii.hexlify(manifest_hash.digest()).decode()):
                    raise ValueError('invalid manifest checksum')
                if source.read(1):
                    raise ValueError('unexpected manifest content')
                complete = True
                break
            if len(parts) != 3:
                raise ValueError('invalid manifest entry')
            name, size, digest = parts
            if (name not in allowed or name in entries or not size.isdigit() or
                    len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest)):
                raise ValueError('invalid manifest entry')
            expected = (int(size), digest)
            if _fingerprint(directory + '/' + name) != expected:
                raise OSError('backup verification failed: ' + name)
            entries[name] = expected
            manifest_hash.update(line.encode())
    if (not entries and not allow_empty) or not complete:
        raise ValueError('empty or incomplete backup')
    return entries


def backup(workspace, label):
    """备份指定工作区的全部槽文件，拒绝覆盖已有备份目录。"""
    return _backup(workspace, label, False)


def _backup(workspace, label, allow_empty):
    directory = _directory(workspace, label)
    names = _names(workspace)
    if not names and not allow_empty:
        raise OSError('workspace has no files to back up')
    if _exists(directory):
        raise OSError('backup already exists: ' + directory)
    os.mkdir(directory)
    entries = []
    for name in names:
        source = FLASH_DIR + '/' + name
        expected = _fingerprint(source)
        target = directory + '/' + name
        _copy(source, target)
        if _fingerprint(target) != expected:
            raise OSError('backup copy failed: ' + name)
        entries.append((name, expected))
    if _names(workspace) != names or any(
            _fingerprint(FLASH_DIR + '/' + name) != expected for name, expected in entries):
        raise OSError('workspace changed during backup')
    # 只有全部文件校验通过后才写清单，未完成的目录不能用于恢复。
    manifest_hash = uhashlib.sha256()
    with open(directory + '/manifest.txt', 'w') as target:
        target.write('XCARDSLC1 ' + workspace + '\n')
        for name, (size, file_hash) in entries:
            line = '{} {} {}\n'.format(name, size, file_hash)
            target.write(line)
            manifest_hash.update(line.encode())
        target.write('END {} {}\n'.format(len(entries), ubinascii.hexlify(manifest_hash.digest()).decode()))
    _manifest(directory, workspace, allow_empty)
    return directory


def verify(workspace, label):
    """校验 SD 备份，并比较当前工作区的文件名、大小及 SHA-256。"""
    entries = _manifest(_directory(workspace, label), workspace)
    current = {name: _fingerprint(FLASH_DIR + '/' + name) for name in _names(workspace)}
    return current == entries


def restore(workspace, label, safety_label, confirm):
    """先备份当前工作区，再从已校验的 SD 快照恢复该工作区。"""
    if confirm != 'RESTORE ' + workspace:
        raise ValueError('explicit workspace confirmation required')
    directory = _directory(workspace, label)
    entries = _manifest(directory, workspace)
    if label == safety_label:
        raise ValueError('safety label must differ from source label')
    current = _names(workspace)
    safety = _backup(workspace, safety_label, True)
    # 先移除该工作区元数据，避免未完成的文件被当作已提交的槽。
    # 此维护操作跨多个文件，断电时需使用 SD 上的备份重新恢复。
    for name in current:
        if name.endswith('.meta'):
            os.remove(FLASH_DIR + '/' + name)
    for name in current:
        if not name.endswith('.meta') and name not in entries:
            os.remove(FLASH_DIR + '/' + name)
    for metadata in (False, True):
        for name in entries:
            if name.endswith('.meta') == metadata:
                target = FLASH_DIR + '/' + name
                _copy(directory + '/' + name, target)
                if _fingerprint(target) != entries[name]:
                    raise OSError('restore copy failed: ' + name + '; safety: ' + safety)
    if not verify(workspace, label):
        raise OSError('restore verification failed; safety: ' + safety)
    return safety

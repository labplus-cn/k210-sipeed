"""Recoverable replacement of the online face and color record files."""
import os


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError as error:
        if error.args and error.args[0] == 2:
            return False
        raise


def active_path(path):
    # A backup denotes an interrupted or unconfirmed commit. Keep using it
    # until a later replacement has been completely written and checked.
    backup = path + '.bak'
    return backup if _exists(backup) else path


def replace_records(path, records):
    if not records:
        raise ValueError('cannot commit an empty enrollment')
    payload = ''.join(str(record) + '\n' for record in records).encode('utf-8')
    backup, pending = path + '.bak', path + '.new'
    current = active_path(path)
    # Verify that an active file can be read before overwriting an old pending
    # candidate. In normal operation init_data creates an empty first file.
    with open(current, 'rb') as source:
        source.read()
    with open(pending, 'wb') as target:
        written = target.write(payload)
        if written is not None and written != len(payload):
            raise OSError('incomplete enrollment write')
        target.flush()
    with open(pending, 'rb') as check:
        if check.read() != payload:
            raise OSError('enrollment verification failed')
    if current == path:
        # The destination must not exist. The K210 SPIFFS rename wrapper
        # deletes an existing destination before renaming.
        if _exists(backup):
            raise OSError('enrollment backup already exists')
        os.rename(path, backup)
    elif _exists(path):
        # A previous commit was interrupted. The backup is still authoritative.
        os.remove(path)
    os.rename(pending, path)
    with open(path, 'rb') as check:
        if check.read() != payload:
            raise OSError('committed enrollment verification failed')
    os.remove(backup)

"""Copy XCard face or color data from K210 Flash to an already mounted SD card.

Run manually from the K210 REPL after stopping the camera application.
The source file is never modified. Existing SD files are never overwritten.
"""

import os

FACE_FILES = {
    'offline': '/flash/xcard_face_offline.txt',
    'creative': '/flash/xcard_face_creative.txt',
    'builtin': '/flash/xcard_face_builtin.txt',
}
COLOR_FILES = {
    'offline': '/flash/xcard_color_offline.txt',
    'creative': '/flash/xcard_color_creative.txt',
}
SD_DIR = '/sd'


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError as error:
        if error.args and error.args[0] == 2:
            return False
        raise


def export_face(workspace='creative'):
    """Export offline, creative or builtin data; return the new SD path."""
    return _export('face', workspace, FACE_FILES)


def export_color(workspace='creative'):
    """Export offline or creative color data; return the new SD path."""
    return _export('color', workspace, COLOR_FILES)


def _export(kind, workspace, files):
    if workspace not in files:
        raise ValueError('invalid ' + kind + ' workspace')
    if 'sd' not in os.listdir('/'):
        raise OSError('SD card is not mounted at /sd')
    source = files[workspace]
    if workspace == 'creative':
        # Updated firmware may retain the last committed records in .bak when
        # an enrollment replacement was interrupted.
        try:
            from xcard_record_store import active_path
        except ImportError:
            active_path = None
            if _exists(source + '.bak'):
                raise OSError('record recovery support unavailable; update camera firmware')
        if active_path is not None:
            source = active_path(source)
    if not _exists(source):
        raise OSError(kind + ' database not found: ' + source)

    stem = SD_DIR + '/xcard_' + kind + '_' + workspace
    destination = stem + '.txt'
    for number in range(1, 100):
        if not _exists(destination):
            break
        destination = stem + '_' + str(number) + '.txt'
    if _exists(destination):
        raise OSError('no free export filename')

    created = False
    try:
        with open(source, 'rb') as src:
            with open(destination, 'wb') as dst:
                created = True
                while True:
                    data = src.read(512)
                    if not data:
                        break
                    written = dst.write(data)
                    if written is not None and written != len(data):
                        raise OSError('incomplete SD write')
        if os.stat(source)[6] != os.stat(destination)[6]:
            raise OSError('export size mismatch')
    except Exception:
        if created:
            try:
                os.remove(destination)
            except OSError:
                pass
        raise
    return destination

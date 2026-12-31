"""Exercise the real SPIFFS stream ioctl with host-side SPIFFS stubs."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'components/micropython/port/src/standard_lib/uos/vfs_spiffs_file.c'


@unittest.skipUnless(shutil.which('cc'), 'host C compiler unavailable')
class SpiffsFlushTests(unittest.TestCase):
    def test_flush_treats_only_negative_spiffs_results_as_errors(self):
        source = SOURCE.read_text(encoding='utf-8')
        start = source.index('STATIC mp_uint_t file_obj_ioctl(')
        opening = source.index('{', start)
        depth = 1
        end = opening + 1
        while depth:
            depth += (source[end] == '{') - (source[end] == '}')
            end += 1
        function = source[start:end]
        harness = r'''
#include <stdint.h>
#include <assert.h>
#define STATIC static
#define MP_STREAM_SEEK 1
#define MP_STREAM_FLUSH 2
#define MP_STREAM_CLOSE 3
#define MP_STREAM_ERROR ((mp_uint_t)-1)
#define MP_EINVAL 22
#define MP_EIO 5
#define MP_OBJ_TO_PTR(obj) (obj)
#define SPIFFS_SEEK_SET 0
#define SPIFFS_SEEK_CUR 1
#define SPIFFS_SEEK_END 2
typedef uintptr_t mp_uint_t;
typedef void *mp_obj_t;
typedef int32_t s32_t;
typedef struct { void *fs; int fd; } spiffs_FILE;
typedef struct { spiffs_FILE fp; } pyb_file_obj_t;
struct mp_stream_seek_t { int whence; int offset; };
static int result;
static int SPIFFS_fflush(void *fs, int fd) { (void)fs; (void)fd; return result; }
static int SPIFFS_close(void *fs, int fd) { (void)fs; (void)fd; return 0; }
static int SPIFFS_lseek(void *fs, int fd, int off, int whence) {
    (void)fs; (void)fd; (void)whence; return off;
}
static int spiffs_error_to_mperrno(int code) { return code == -10001 ? 28 : 5; }
''' + function + r'''
int main(void) {
    pyb_file_obj_t obj = { .fp = { .fs = 0, .fd = 1 } };
    int error = 99;
    result = 0;
    assert(file_obj_ioctl(&obj, MP_STREAM_FLUSH, 0, &error) == 0 && error == 0);
    result = 37;
    assert(file_obj_ioctl(&obj, MP_STREAM_FLUSH, 0, &error) == 0 && error == 0);
    result = -10001;
    assert(file_obj_ioctl(&obj, MP_STREAM_FLUSH, 0, &error) == MP_STREAM_ERROR && error == 28);
    result = -10050;
    assert(file_obj_ioctl(&obj, MP_STREAM_FLUSH, 0, &error) == MP_STREAM_ERROR && error == 5);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            cfile = pathlib.Path(tmp) / 'flush.c'
            binary = pathlib.Path(tmp) / 'flush'
            cfile.write_text(harness, encoding='utf-8')
            subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                            str(cfile), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()

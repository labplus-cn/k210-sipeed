"""K210 只读输出在线和离线自学习文件的 SHA-256。"""
import os
import ubinascii
import uhashlib


def report(prefix):
    names = [name for name in os.listdir('/flash')
             if name == prefix or name.startswith(prefix + '.')]
    names.sort()
    print('工作区:', prefix, '文件数:', len(names))
    for name in names:
        digest = uhashlib.sha256()
        size = 0
        try:
            with open('/flash/' + name, 'rb') as source:
                while True:
                    chunk = source.read(512)
                    if not chunk:
                        break
                    size += len(chunk)
                    digest.update(chunk)
            print(name, '字节:', size, 'SHA256:', ubinascii.hexlify(digest.digest()).decode())
        except Exception as error:
            print(name, '读取失败:', error)


report('xcard_slc_creative.classifier')
report('xcard_slc_offline.classifier')

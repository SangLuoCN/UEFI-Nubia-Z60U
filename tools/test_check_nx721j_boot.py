"""用合成数据测试检查器，不生成可启动镜像。"""
from contextlib import redirect_stdout
import gzip
import io
import json
import lzma
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import check_nx721j_boot as boot


class ImageChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'boot.img'
        self.identity = self.path.with_suffix('.h')
        self.sector = bytearray(512)
        self.sector[11:13] = b'\x00\x02'
        self.sector[32] = 1
        self.sector[71:82] = b'NX721J     '
        self.sector[82:90] = b'FAT32   '
        self.sector[510:] = b'\x55\xaa'
        self.crc = zlib.crc32(self.sector)
        self.identity.write_text(f'#define NX721J_PAYLOAD_BYTES 512ULL\n'
                                 f'#define NX721J_PAYLOAD_CRC32 {self.crc:#x}U\n'
                                 '#define NX721J_PAYLOAD_FAT_LABEL "NX721J     "\n')

    def make_image(self, payload, with_driver=True):
        fv = b'_FVH' + (boot.DRIVERS['Nx721jBootMemoryDxe'] if with_driver else b'')
        compressed = lzma.compress(fv, format=lzma.FORMAT_ALONE)
        section = (len(compressed) + 24).to_bytes(3, 'little') + b'\x02'
        section += boot.GUIDED + struct.pack('<HH', 24, 1) + compressed
        kernel = gzip.compress(b'shim' + section.ljust(0x300000, b'\0'))
        header = bytearray(4096)
        struct.pack_into('<8sIIII', header, 0, b'ANDROID!', len(kernel), len(payload), 0, 1584)
        header[40] = 4
        self.path.write_bytes(header + kernel.ljust(boot.align(len(kernel)), b'\0')
                              + bytes(payload).ljust(boot.align(len(payload)), b'\0'))

    def run_check(self, code, text):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(boot.check(self.path, self.identity), code)
        self.assertIn(text, out.getvalue())

    def test_match(self):
        self.make_image(self.sector)
        self.run_check(0, 'Nx721jBootMemoryDxe  找到 GUID')

    def test_driver_warning(self):
        self.make_image(self.sector, False)
        self.run_check(0, '没有找到 GUID')

    def test_changed_payload(self):
        self.sector[120] ^= 1
        self.make_image(self.sector)
        self.run_check(1, 'CRC32 不符')

    def test_bad_label(self):
        self.sector[71] = 0
        self.make_image(self.sector)
        self.run_check(1, '卷标不符')

    def test_dummy(self):
        self.make_image(b'dummy')
        self.run_check(1, '没有完整 FAT')

    def test_truncated(self):
        self.make_image(self.sector)
        self.path.write_bytes(self.path.read_bytes()[:-512])
        with self.assertRaises(ValueError):
            boot.check(self.path, self.identity)

    def test_report(self):
        self.path = self.path.with_suffix('.img.json')
        self.path.write_text(json.dumps(dict(ramdisk_bytes=512, ramdisk_crc32=f'{self.crc:08x}')))
        self.run_check(0, '仅比对打包报告')


if __name__ == '__main__':
    unittest.main()

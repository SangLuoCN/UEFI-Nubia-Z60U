"""NX721J boot-v4 packing tests, with the locally built FD and real mtools FAT."""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import zlib

import nx721j_embedded as nx

BOARD = Path(os.getenv('NX721J_BOARD_ROOT', nx.ROOT.parent / 'UniXNU-Nubia-Z60U'))
BUILD = BOARD / 'scripts/build-nx721j-payload.py'
FD = nx.ROOT/'Build/nx721jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd'


class PackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.work = Path(cls.tmp.name)
        cls.fat = cls.work/'disk.img'
        cls.out = cls.work/'test.img'
        cls.stock = cls.work/'header'
        h = bytearray(nx.board_header())
        h[44:51] = b'test=ok'
        cls.stock.write_bytes(h)
        subprocess.run([sys.executable, BUILD, '--menu-only', '--size-mib', '64', '--output', cls.fat],check=True)

    def test_menu_and_stock_header(self):
        result = nx.package(FD,self.fat,self.stock,None,self.out)
        self.assertEqual(result['mode'],'menu-only')
        data = self.out.read_bytes()
        self.assertEqual(data[12:nx.PAGE],self.stock.read_bytes()[12:])
        self.assertEqual(nx.inspect(data)['fat_sha256'],nx.sha(self.fat.read_bytes()))
        with self.assertRaises(ValueError):
            nx.inspect(data[:-nx.PAGE])
        broken = bytearray(data)
        broken[nx.PAGE+30] ^= 1
        with self.assertRaises((ValueError,zlib.error)):
            nx.inspect(broken)

    def test_passive_menu_layout(self):
        # Structural fixture only. Never distributed or launched as an XNU kernel.
        adt = self.work/'probe.adt'
        kernel = self.work/'fixture'
        fat = self.work/'passive.img'
        kernel.write_bytes(struct.pack('<10I',0xfeedfacf,0x100000c,0,2,1,8,0,0,0,8))
        subprocess.run([sys.executable, BOARD/'scripts/make-nx721j-adt.py',
                        '--dram-base','0x80000000','--dram-size','0x80000000',
                        '--arm-io-size','0x20000000','--output',adt],check=True)
        subprocess.run([sys.executable,BUILD,'--kernel',kernel,'--adt',adt,
                        '--kernel-arg','native-ufs-target=nx721j','--kernel-arg','native-ufs-probe=2',
                        '--size-mib','64','--output',fat],check=True)
        result = nx.package(FD,fat,None,None,self.out)
        self.assertEqual(result['mode'],'passive-ufs')

    def test_window_bound(self):
        nx.compile_shim(nx.MAX_FAT,0)
        for size in (0,513,nx.MAX_FAT+512):
            with self.assertRaises(ValueError):
                nx.compile_shim(size,0)

    def test_no_duplicate_android_ramdisk_or_signature(self):
        for offset in [12,20,40,1580]:
            hdr = bytearray(self.stock.read_bytes())
            hdr[offset] ^= 1
            with self.assertRaises(ValueError):
                nx.check_header(hdr)

    def test_fat_identity(self):
        data = bytearray(self.fat.read_bytes())
        for i in [11,13,16,32,71,82,510]:
            old = data[i]
            data[i] = 0 if old else 1
            with self.assertRaises(ValueError):
                nx.check_fat(data)
            data[i] = old

    def test_shim_descriptor(self):
        shim = nx.compile_shim(64 << 20, 0xabcdef01)
        for i in [8,16,56,4072,4080,4088,4092]:
            bad = bytearray(shim)
            bad[i] ^= 1
            with self.assertRaises(ValueError):
                nx.check_shim(bad,64 << 20,0xabcdef01)

    def test_refuse_foreign_dtb_and_preserve_output(self):
        self.out.write_bytes(b'previous')
        with self.assertRaisesRegex(ValueError,'giulia'):
            nx.package(FD,self.fat,None,nx.ROOT/'Resources/DTBs/nx721j.dtb',self.out)
        self.assertEqual(self.out.read_bytes(),b'previous')

    def test_wrong_fd(self):
        with self.assertRaises(ValueError):
            nx.check_fd(bytes(nx.FD_SIZE))

    def test_reject_mixed_profiles(self):
        result = subprocess.run([sys.executable,nx.ROOT/'build_uefi.py','-d','nx721j',
                                 '--nx721j-embedded','--nx721j-vendor-hw'],capture_output=True)
        self.assertIn(b'Stage 1 only',result.stderr)
        self.assertNotEqual(result.returncode,0)


if __name__ == '__main__':
    unittest.main()

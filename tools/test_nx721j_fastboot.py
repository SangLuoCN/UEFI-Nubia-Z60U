"""Host tests only. This file does not open USB devices."""
import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch

module = runpy.run_path(str(Path(__file__).with_name("nx721j-fastboot.py")))
Fastboot = module["Fastboot"]


def stub(responses):
    client = Fastboot.__new__(Fastboot)
    client.tx = Mock()
    client.rx = Mock()
    client.tx.write.side_effect = lambda data, timeout: len(data)
    client.rx.read.side_effect = responses
    return client


class TransportTests(unittest.TestCase):
    def test_discover_by_class(self):
        dev = MagicMock(bDeviceClass=0, idVendor=0x19d2, idProduct=0x1234)
        dev.__iter__.return_value = [[Mock(bInterfaceClass=255, bInterfaceSubClass=66, bInterfaceProtocol=3)]]
        with patch.object(module["libusb_package"], 'find', return_value=[dev]):
            self.assertIs(module["find_target"](), dev)
        dev.get_active_configuration.assert_not_called()

    def test_discovery_stops_without_single_target(self):
        fb = MagicMock(bDeviceClass=0, idVendor=0x18d1, idProduct=0xd00d)
        fb.__iter__.return_value = [[Mock(bInterfaceClass=255, bInterfaceSubClass=66, bInterfaceProtocol=3)]]
        adb = MagicMock(bDeviceClass=0, idVendor=0x18d1, idProduct=0xd00d)
        adb.__iter__.return_value = [[Mock(bInterfaceClass=255, bInterfaceSubClass=66, bInterfaceProtocol=1)]]
        diag = Mock(bDeviceClass=0, idVendor=0x19d2, idProduct=0x112)
        for devices in [[], [fb,fb], [adb], [diag], [Mock(bDeviceClass=9)]]:
            with patch.object(module["libusb_package"], 'find', return_value=devices):
                with self.assertRaises(ValueError):
                    module["find_target"]()

    def test_foreign_serial_not_claimed(self):
        d = Mock(serial_number='other')
        with patch.object(module['SERIAL_DIGEST'].__class__, 'read_text', return_value='0'*64):
            with self.assertRaisesRegex(ValueError, 'Wrong phone'):
                Fastboot(d)
        d.get_active_configuration.assert_not_called()

    def test_userspace_stops_before_boot(self):
        client = stub([b"OKAYpineapple", b"OKAYyes", b"OKAYyes"])
        client.probe()
        with self.assertRaises(ValueError):
            client.boot()
        self.assertEqual([c.args[0] for c in client.tx.write.call_args_list],
                         [b'getvar:product', b'getvar:is-userspace', b'getvar:unlocked'])

    def test_unknown_or_locked_rejected(self):
        for replies in [[b'FAILunsupported'], [b'OKAY'], [b'OKAYno', b'OKAYno']]:
            client = stub([b'OKAYpineapple', *replies])
            with self.assertRaises(ValueError):
                client.probe()
            self.assertFalse(client.can_boot)

    def test_short_write(self):
        client = stub([])
        client.tx.write.side_effect = lambda data, timeout: len(data)-1
        with self.assertRaises(ValueError):
            client.probe()

    def test_size_mismatch(self):
        client = stub([b'DATA00000001'])
        with self.assertRaises(ValueError):
            client.download(b'abc')
        self.assertEqual(client.tx.write.call_count,1)

    def test_partial_last_packet(self):
        data = b'x' * 659456
        client = stub([b'OKAYpineapple', b'OKAYyes', b'OKAYyes',
                       b'INFOstarting', b'DATA000a1000', b'OKAY'])
        client.probe()
        client.download(data)
        args = [c.args[0] for c in client.tx.write.call_args_list]
        self.assertEqual(args[3], b'download:000a1000')
        self.assertEqual(b''.join(args[4:]), data)
        self.assertEqual(len(args[-1]),4096)
        self.assertNotIn(b'boot',args)


if __name__ == '__main__':
    unittest.main()

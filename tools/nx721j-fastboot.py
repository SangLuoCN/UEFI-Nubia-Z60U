#!/usr/bin/env python3
"""Local NX721J Fastboot transport. Default is a read-only product check.
Only supports the two pinned diagnostic images. No flash/reboot/slot operations.
Requires pyusb and libusb-package. Do not run a second USB client concurrently.
"""
import argparse
import hashlib
import sys
import time
from pathlib import Path

import libusb_package
import usb.core
import usb.util

ROOT = Path(__file__).resolve().parents[1]
SERIAL_DIGEST = ROOT / '.local-build/nx721j-adb-id.sha256'
KNOWN = {
    64: '546dc22f8d994ae35858cead9d9ac9861ca14987f5db8245ad1d0defcea363d0',
    192: 'b83f859cdbf4d27da7623133758feb9fd602ddb0d66cc59ec4f0330b27764928',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def is_fastboot(intf):
    return (intf.bInterfaceClass, intf.bInterfaceSubClass, intf.bInterfaceProtocol) == (255, 66, 3)


def find_target(wait=0):
    """Only inspect descriptors until one Fastboot interface appears.

    VID:PID can differ between ABL and recovery. A matching interface alone
    never authorizes a command: Fastboot.__init__ verifies the serial first.
    """
    end = time.monotonic() + wait
    previous = None
    while True:
        candidates = []
        visible = []
        for dev in libusb_package.find(find_all=True):
            if dev.bDeviceClass == 9:
                continue
            name = f'{dev.idVendor:04x}:{dev.idProduct:04x}'
            if name in ('19d2:0112', '05c6:9008'):
                raise ValueError(f'Diagnostic USB {name}, no Fastboot commands sent')
            try:
                # libusb reads the cached configuration descriptors here.
                if any(is_fastboot(i) for cfg in dev for i in cfg):
                    candidates.append(dev)
                    name += ' Fastboot'
            except (usb.core.USBError, ValueError):
                name += ' descriptors unavailable'
            visible.append(name)
        if visible != previous:
            print('USB (non-hub):', ', '.join(visible) or 'none', flush=True)
            previous = visible
        if candidates:
            require(len(candidates) == 1, 'Multiple Fastboot targets')
            return candidates[0]
        remaining = end - time.monotonic()
        require(remaining > 0, 'No USB Fastboot interface (ff/42/03). No transfer.')
        time.sleep(min(0.75, remaining))


class Fastboot:
    def __init__(self, device):
        target = SERIAL_DIGEST.read_text().strip()
        serial = device.serial_number
        require(serial and hashlib.sha256(serial.encode()).hexdigest() == target,
                'Wrong phone or no serial number')
        cfg = device.get_active_configuration()
        matches = [i for i in cfg if is_fastboot(i)]
        require(len(matches) == 1, 'Expected one Fastboot interface')
        intf = matches[0]
        bulk = [ep for ep in intf if usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK]
        self.tx, = [ep for ep in bulk if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT]
        self.rx, = [ep for ep in bulk if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN]
        # Do not reset, reconfigure or clear either endpoint before a command.
        usb.util.claim_interface(device, intf.bInterfaceNumber)

    def write(self, data):
        n = self.tx.write(data, timeout=5000)
        require(n == len(data), f'Short USB write: {n} / {len(data)}')

    def reply(self, timeout=5):
        deadline = time.monotonic()+timeout
        for _ in range(64):
            remaining = int((deadline-time.monotonic())*1000)
            require(remaining > 0, 'Deadline waiting for fastboot reply')
            packet = bytes(self.rx.read(1024, timeout=remaining))
            if packet[:4] in (b'INFO', b'TEXT'):
                continue
            if packet.startswith(b'FAIL'):
                raise ValueError('Bootloader rejected request: '+packet[4:160].decode('ascii','replace'))
            require(packet[:4] in (b'OKAY', b'DATA'), 'Unexpected Fastboot response')
            return packet[:4], packet[4:]
        raise ValueError('Too many progress messages')

    def probe(self):
        self.can_boot = False
        self.write(b'getvar:product')
        status, product = self.reply()
        require(status == b'OKAY' and product == b'pineapple', 'Unexpected platform')
        print('Serial matched. getvar:product -> OKAYpineapple', flush=True)
        self.write(b'getvar:is-userspace')
        status, mode = self.reply()
        require(status == b'OKAY' and mode in (b'yes', b'no'), 'Fastboot mode unconfirmed')
        print('getvar:is-userspace ->',mode.decode(),flush=True)
        self.write(b'getvar:unlocked')
        status, unlocked = self.reply()
        require(status == b'OKAY' and unlocked == b'yes', 'Unlock state not verified')
        self.can_boot = (mode == b'no')

    def download(self, data):
        start = time.monotonic()
        self.write(f'download:{len(data):08x}'.encode())
        status, length = self.reply()
        require(status == b'DATA' and len(length)==8 and int(length,16)==len(data),
                'Bootloader did not accept requested length')
        print('DATA'+length.decode(),flush=True)
        for offset in range(0,len(data),16384):
            self.write(data[offset:offset+16384])
        status, _ = self.reply(15)
        require(status==b'OKAY', 'No final download OKAY')
        print(f'RAM transfer: {len(data)} bytes -> OKAY in {time.monotonic()-start:.3f}s',flush=True)

    def boot(self):
        require(self.can_boot, 'Refusing boot in userspace fastbootd')
        self.write(b'boot')
        status, _ = self.reply(35)
        require(status==b'OKAY', 'No boot OKAY')
        print('Bootloader accepted boot. Check the phone display for NX721J FAT OK.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', nargs='?', default='probe',choices=['probe','ram-check','boot-menu'])
    parser.add_argument('--size',type=int,choices=KNOWN,default=64)
    parser.add_argument('--wait', type=int, default=0, help='wait for USB discovery only (0 to 180 seconds)')
    args=parser.parse_args()
    require(0 <= args.wait <= 180, 'Invalid wait time')
    data=None
    if args.mode != 'probe':
        data=(ROOT/f'Z60U-output/NX721J-menu-{args.size}.img').read_bytes()
        require(hashlib.sha256(data).hexdigest()==KNOWN[args.size], 'Image does not match pinned menu')
    device=find_target(args.wait)
    try:
        fb=Fastboot(device)
        fb.probe()
        if args.mode == 'boot-menu':
            require(fb.can_boot, 'Userspace fastbootd: no boot command sent')
        if data is not None:
            fb.download(data)
        if args.mode == 'boot-menu':
            fb.boot()
        else:
            print('No boot command sent.')
    finally:
        usb.util.dispose_resources(device)


if __name__=='__main__':
    try:
        main()
    except (OSError, ValueError,usb.core.USBError) as e:
        sys.exit(f'Stopped without retry: {e}')

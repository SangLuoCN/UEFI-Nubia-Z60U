#!/usr/bin/env python3
"""Execute the packed ARM64 shim and DXE under Unicorn with mock EFI services.
No ABL, SEC, BDS or real DiskIo/Fat driver is emulated. mtools reads the FAT.
"""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib
from uuid import UUID

import pefile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_PC, UC_ARM64_REG_LR, UC_ARM64_REG_SP
from nx721j_embedded import PAGE, START, END, FD_BASE, FD_SIZE, ROOT, inspect, fvmain, require

MAIL = 0xA7601000
STOP = 0x120000
ST, BS, FS, DIR, FILE, BUF = (0x100000 + i*4096 for i in range(6))
ERR = 1 << 63
RET = bytes.fromhex('c0035fd6')


def q(value):
    return struct.pack('<Q', value)


def word(cpu, addr):
    return int.from_bytes(cpu.mem_read(addr, 8), 'little')


def run_shim(blob, address, valid):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(FD_BASE, 0x600000)
    cpu.mem_map(address, (len(blob)+PAGE-1) & -PAGE)
    cpu.mem_write(address, blob)
    cpu.mem_write(MAIL, b'NX72PLD1')
    cpu.reg_write(UC_ARM64_REG_X0, 0x12340000)
    cpu.emu_start(address, FD_BASE, count=3000000 if valid else 128)
    at_fd = cpu.reg_read(UC_ARM64_REG_PC) == FD_BASE
    require(at_fd == valid, 'unexpected shim jump')
    if not valid:
        require(word(cpu, MAIL) == 0 and not any(cpu.mem_read(FD_BASE, 64)), 'stale marker or FD write')
        return
    require(cpu.reg_read(UC_ARM64_REG_X0) == 0x12340000, 'x0 changed')
    require(cpu.mem_read(FD_BASE, FD_SIZE) == blob[PAGE:PAGE+FD_SIZE], 'FD relocation mismatch')
    payload = memoryview(blob)[PAGE+FD_SIZE:]
    crc = zlib.crc32(payload)
    box = bytes(cpu.mem_read(MAIL, 32))
    require(box == struct.pack('<8sQQII', b'NX72PLD1',address+PAGE+FD_SIZE,len(payload),
                               crc,crc^0xffffffff), 'mailbox ABI mismatch')
    return cpu, box


def run_driver(cpu, box, efi, debug_rva, config, sector):
    # PE preferred base 0 in this build. Do not emulate serial/GOP hardware.
    pe = pefile.PE(data=efi)
    require(pe.OPTIONAL_HEADER.ImageBase == 0, 'expected EDK II image base 0')
    cpu.mem_map(0, 0x20000)
    cpu.mem_write(0, pe.get_memory_mapped_image())
    cpu.mem_map(ST, 0x30000)
    cpu.mem_write(debug_rva, RET)
    cpu.mem_write(ST+96, q(BS))
    state = {}
    for offset in (0x158,0x148,0x108,0x98,0x140):
        cpu.mem_write(BS+offset, q(0x110000+offset))
        cpu.mem_write(0x110000+offset, RET)
    for ptr,offset in [(FS+8,0x200),(DIR+8,0x210),(DIR+16,0x220),(FILE+32,0x230),(FILE+16,0x220)]:
        cpu.mem_write(ptr, q(0x110000+offset))
        cpu.mem_write(0x110000+offset, RET)

    def services(c, pc, size, unused):
        a,b,d,e,f = [c.reg_read(UC_ARM64_REG_X0+i) for i in range(5)]
        op = pc-0x110000
        status = 0
        if op == 0x158:
            crc = 0
            for pos in range(0,b,1<<20):
                crc = zlib.crc32(c.mem_read(a+pos,min(1<<20,b-pos)),crc)
            c.mem_write(d,struct.pack('<I',crc))
        elif op == 0x148:
            require(c.mem_read(e,16)==UUID('964e5b21-6459-11d2-8e39-00a0c969723b').bytes_le,'Block I/O GUID')
            state['block'] = f
            c.mem_write(a,q(0x1234))
        elif op == 0x108:
            require(a==0x1234 and e==1,'expected recursive ConnectController on disk')
            state['connected'] = True
        elif op == 0x98:
            require(state.get('connected') and a==0x1234,'wrong handle')
            guid = UUID(bytes_le=bytes(c.mem_read(b,16)))
            if str(guid)=='964e5b22-6459-11d2-8e39-00a0c969723b':
                c.mem_write(d,q(FS))
            else:
                require(str(guid)=='ce345171-ba0b-11d2-8e4f-00a0c969723b','DiskIo GUID')
                c.mem_write(d,q(0x5678))
        elif op == 0x200:
            c.mem_write(b,q(DIR))
        elif op == 0x210:
            path = r'\EFI\UniXNU\unixnu.toml'.encode('utf-16-le') + b'\0\0'
            require(c.mem_read(d,len(path))==path and e==1,'wrong menu path/mode')
            c.mem_write(b,q(FILE))
        elif op == 0x230:
            require(a==FILE and word(c,b)==1, 'unexpected config read')
            c.mem_write(d,config[:1])
            state['read'] = True
        elif op == 0x220:
            state.setdefault('closed',[]).append(a)
        elif op == 0x140:
            status = ERR | 14  # GOP not installed in the mock
        else:
            raise ValueError(f'unexpected call {op:x}')
        c.reg_write(UC_ARM64_REG_X0,status)

    cpu.hook_add(UC_HOOK_CODE,services,begin=0x110000,end=0x110300)

    def call(entry,*args):
        for i,arg in enumerate(args):
            cpu.reg_write(UC_ARM64_REG_X0+i,arg)
        cpu.reg_write(UC_ARM64_REG_LR,STOP)
        cpu.reg_write(UC_ARM64_REG_SP,STOP-16)
        cpu.emu_start(entry,STOP,count=200000)
        require(cpu.reg_read(UC_ARM64_REG_PC)==STOP,'driver timeout')
        return cpu.reg_read(UC_ARM64_REG_X0)

    def entry(record):
        cpu.mem_write(MAIL,record)
        rc = call(pe.OPTIONAL_HEADER.AddressOfEntryPoint,0x123,ST)
        require(word(cpu,MAIL)==0,'mailbox not consumed')
        return rc

    address = int.from_bytes(box[8:16],'little')
    for bad in (bytes(32),box[:8]+q(END-4096)+box[16:],box[:8]+q(address+512)+box[16:],
                box[:16]+q(0xfffffffffffffe00)+box[24:],box[:-1]+bytes([box[-1]^1])):
        require(entry(bad) & ERR and not state,'invalid handoff installed a disk')
    for index,code in [(71,10),(9000,27)]:
        old = cpu.mem_read(address+index,1)[0]
        cpu.mem_write(address+index,bytes([old ^ 1]))
        require(entry(box)==ERR|code and not state,'corrupt payload accepted')
        cpu.mem_write(address+index,bytes([old]))
    require(entry(box)==0 and state.get('read') and state.get('closed')==[FILE,DIR], 'config not consumed')
    block = state['block']
    read,write = word(cpu,block+24),word(cpu,block+32)
    require(call(read,block,1,0,512,BUF)==0 and cpu.mem_read(BUF,512)==sector,'sector mismatch')
    require(call(write,block,1,0,512,BUF)==ERR|8,'write allowed')
    require(call(read,block,1,0,511,BUF)==ERR|4,'short sector')
    require(call(read,block,1,int.from_bytes(box[16:24],'little')//512,512,BUF)==ERR|2,'overrun')
    require(call(read,block,2,0,512,BUF)==ERR|2,'wrong media ID')
    print('PASS DXE: 7 invalid records/volumes refused, one-shot mailbox, same-handle config path, read-only Block I/O')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    parser.add_argument('--build',type=Path,default=ROOT/'Build/nx721jPkg/DEBUG_CLANGPDB')
    args = parser.parse_args()
    data = args.image.read_bytes()
    report = inspect(data)
    blob = zlib.decompress(data[PAGE:],31)
    run_shim(blob, START-PAGE, False)
    run_shim(blob, END-PAGE, False)
    run_shim(blob, END-((len(blob)+PAGE-1)&-PAGE), True)
    cpu,box = run_shim(blob, START, True)
    print('PASS shim: relocation, x0, size, CRC, low/high load addresses, two invalid windows')
    arch = args.build/'AARCH64'
    efi = (arch/'Nx721jEmbeddedDxe.efi').read_bytes()
    require(efi in fvmain(blob[PAGE:PAGE+FD_SIZE]), 'DXE does not match the packed FD')
    linker_map = arch/'nx721jPkg/Drivers/Nx721jBootMemoryDxe/Nx721jEmbeddedDxe/OUTPUT/Nx721jEmbeddedDxe.map'
    debug = next(int(s.split()[0],16) for s in linker_map.read_text().splitlines() if s.endswith(' DebugPrint'))
    with tempfile.TemporaryDirectory() as tmp:
        disk = Path(tmp)/'volume.img'
        disk.write_bytes(memoryview(blob)[PAGE+FD_SIZE:])
        config = subprocess.check_output(['mtype','-i',disk,'::/EFI/UniXNU/unixnu.toml'])
        require(config, 'empty config')
    run_driver(cpu, box, efi, debug, config, blob[PAGE+FD_SIZE:PAGE+FD_SIZE+512])
    print('PASS mtools: actual config read from',report['fat_bytes'],'FAT bytes')


if __name__ == '__main__':
    main()

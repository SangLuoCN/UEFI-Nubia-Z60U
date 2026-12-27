"""NX721J Stage 1 FAT handoff. Host files only. No access to phones."""
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import tomllib
from uuid import UUID
import zlib

ROOT = Path(__file__).resolve().parents[1]
PAGE = 4096
FD_BASE, FD_SIZE = 0xA7100000, 0x300000
START, END = 0xA8000000, 0xB8000000
MAX_FAT = END - START - PAGE - FD_SIZE
HEADER = 1584
CONFIG = ROOT / 'Resources/Configs/nx721j.toml'
LZMA_GUID = UUID('ee4e5898-3914-4259-9d6e-dc7bd79403cf').bytes_le
APRIORI = 'fc510ee7-ffdc-11d4-bd41-0080c73c8881'
ORDER = {
    'DevicePath': '9b680fce-ad6b-4f3a-b60b-f59899003443',
    'DiskIo': '6b38f7b4-ad98-40e9-9093-aca2b5a253c4',
    'English': 'cd3bafb6-50fb-4fe8-8e4e-ab74d2c1a600',
    'Fat': '961578fe-b6b7-44c3-af35-6bc705cd2b1f',
    'Nx721jEmbeddedDxe': '642ba794-89ce-4b7d-b49b-eaecf85c0189',
    'Bds': '6d33944a-ec75-4855-a54d-809c75241f6c',
}
REQUIRED = {
    **ORDER,
    'SimpleFb': 'dcfd1e6d-788d-4ffc-8e1b-ca2f75651a92',
    'UniXNU': '9b665204-a133-47a2-9396-9e2b370a4e25',
    'UniXNUDxe': '29b950cf-586d-49ea-9d71-f88645ccdaf6',
    'DarwinBoot': '1b64af87-8415-4b57-9b16-680d70913b9f',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fvmain(fd):
    """Locate the actual GUIDED section, skipping GUID literals in SEC."""
    require(len(fd) == FD_SIZE and fd[40:44] == b'_FVH', 'expected 3 MiB NX721J FD')
    pos = 0
    while True:
        pos = fd.find(LZMA_GUID, pos + 1)
        require(pos >= 0, 'missing LZMA FVMAIN section')
        if pos < 4 or fd[pos-1] != 2 or pos+20 > len(fd):
            continue
        base = pos - 4
        end = base + int.from_bytes(fd[base:pos-1], 'little')
        start = base + struct.unpack_from('<H', fd, pos+16)[0]
        if not pos+20 <= start < end <= len(fd):
            continue
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 << 20)
        raw = decoder.decompress(fd[start:end], max_length=16 << 20)
        require(decoder.eof, 'truncated or oversized FVMAIN')
        at = raw.find(b'_FVH') - 40
        require(at >= 0, 'missing FV header')
        size = struct.unpack_from('<Q', raw, at+32)[0]
        require(56 <= size <= len(raw)-at, 'bad FV length')
        return raw[at:at+size]


def check_fd(fd):
    fv = fvmain(fd)
    at = (struct.unpack_from('<H', fv, 48)[0] + 7) & ~7
    files = {}
    while at + 24 <= len(fv) and fv[at:at+24] != b'\xff'*24:
        size = int.from_bytes(fv[at+20:at+23], 'little')
        require(24 <= size <= len(fv)-at, 'malformed FFS file')
        if fv[at+18] != 0xf0:
            name = str(UUID(bytes_le=fv[at:at+16]))
            require(name not in files, f'duplicate FFS file {name}')
            files[name] = fv[at+24:at+size]
        at = (at + size + 7) & ~7
    for name, guid in REQUIRED.items():
        require(guid in files, f'FD missing {name}, rebuild with --nx721j-embedded')
    require('9e4a3b1d-7f8a-4b36-9d25-6c8f2a1e40b7' not in files, 'legacy disk driver also present')
    section = files.get(APRIORI, b'')
    require(section[3:4] == b'\x19' and len(section)%16 == 4, 'bad DXE APRIORI')
    order = [str(UUID(bytes_le=section[i:i+16])) for i in range(4, len(section), 16)]
    require(all(order.count(g) == 1 for g in ORDER.values()), 'incomplete DXE APRIORI')
    require([g for g in order if g in ORDER.values()] == list(ORDER.values()), 'unsafe DXE order')
    return list(ORDER)


def check_fat(fat):
    n = len(fat)
    require(512 <= n <= MAX_FAT and n%512 == 0, 'FAT outside NX721J kernel reservation')
    require(fat[510:512] == b'\x55\xaa' and fat[11:13] == b'\0\x02' and
            fat[71:82] == b'NX721J     ' and fat[82:90] == b'FAT32   ', 'expected NX721J FAT32')
    require(struct.unpack_from('<I', fat, 32)[0]*512 == n, 'FAT BPB length mismatch')
    spc = fat[13]
    reserved = struct.unpack_from('<H', fat, 14)[0]
    fat_sectors = struct.unpack_from('<I', fat, 36)[0]
    require(reserved and fat[16] in (1, 2) and spc in (1, 2, 4, 8, 16, 32, 64, 128),
            'invalid FAT geometry')
    clusters = (n//512 - reserved - fat[16]*fat_sectors)//spc
    require(clusters >= 65525 and (clusters+2)*4 <= fat_sectors*512, 'invalid FAT32 cluster count')


def read_payload_file(path, name):
    backend = os.environ.get('NX721J_FAT_BACKEND', 'python' if os.name == 'nt' else 'mtools')
    if backend == 'python':
        from pyfatfs.PyFatFS import PyFatFS
        from fs.errors import FSError
        try:
            with PyFatFS(str(path), read_only=True) as volume:
                return volume.readbytes('/EFI/UniXNU/' + name)
        except FSError as exc:
            raise ValueError(f'cannot read {name} from FAT: {exc}') from exc
    require(backend == 'mtools', 'NX721J_FAT_BACKEND must be python or mtools')
    tool = shutil.which('mtype')
    require(tool, 'mtools: mtype not found')
    return subprocess.check_output([tool, '-i', path, '::/EFI/UniXNU/'+name])


def check_menu(path):
    """Read the same volume and path used by UniXNULib, without mounting it."""
    def read(name):
        return read_payload_file(path, name)
    cfg = tomllib.loads(read('unixnu.toml').decode('utf8'))
    items = cfg.get('entry', [])
    require(cfg.get('version') == 1 and len(items) == 1, 'expected one NX721J probe entry')
    entry = items[0]
    require(cfg.get('boot', {}).get('default') == entry.get('id') and entry.get('id'),
            'invalid probe default')
    if entry.get('type') == 'action':
        require(entry.get('action') == 'exit', 'unsupported diagnostic action')
        return 'menu-only'
    require(entry.get('type') == 'xnu' and entry.get('path') == 'Payloads/kernel.macho',
            'expected NX721J XNU menu path')
    flags = [a for a in entry.get('args','').split() if a.startswith('native-ufs-')]
    require(sorted(flags) == ['native-ufs-probe=2', 'native-ufs-target=nx721j'],
            'expected NX721J passive UFS arguments')
    kernel = read('Payloads/kernel.macho')
    require(32 <= len(kernel) <= 128 << 20 and struct.unpack_from('<II', kernel) == (0xfeedfacf, 0x100000c),
            'expected ARM64 Mach-O')
    count, cmd_size = struct.unpack_from('<II', kernel, 16)
    require(count and 8*count <= cmd_size <= len(kernel)-32, 'invalid Mach-O commands')
    adt = read('Payloads/kernel.macho.adt')
    require(len(adt) <= 16 << 20 and b'device-tree' in adt and b'nx721j' in adt.lower(), 'expected NX721J ADT')
    if 'initrd' in entry:
        require(entry['initrd'] == 'Payloads/scratch-data.img' and read(entry['initrd']), 'invalid initrd')
    return 'passive-ufs'


def llvm(name):
    found = shutil.which(name)
    if found:
        return found
    for prefix in ('/opt/homebrew/opt/llvm/bin', '/usr/local/opt/llvm/bin'):
        if (Path(prefix)/name).is_file():
            return str(Path(prefix)/name)
    raise ValueError(f'{name} not found')


def compile_shim(size, crc):
    require(512 <= size <= MAX_FAT and size%512 == 0, 'bad payload size')
    with tempfile.TemporaryDirectory() as tmp:
        obj, raw = Path(tmp)/'shim.o', Path(tmp)/'shim.bin'
        subprocess.run([llvm('clang'), '--target=aarch64-none-elf', '-c', '-DNX721J_EMBEDDED=1',
                        '-DREQUIRES_KERNEL_HEADER=1', f'-DFD_BASE={FD_BASE}', f'-DFD_SIZE={FD_SIZE}',
                        f'-DPAYLOAD_SIZE={size}', f'-DPAYLOAD_CRC32={crc}',
                        ROOT/'BootShim/BootShim.S', '-o', obj], check=True)
        subprocess.run([llvm('llvm-objcopy'), '-O', 'binary', obj, raw], check=True)
        symbols = subprocess.check_output([llvm('llvm-nm'), '-n', obj], text=True)
        require(any(s.endswith(' _Payload') and int(s.split()[0],16) == PAGE
                    for s in symbols.splitlines()), 'BootShim FD offset is not 4096')
        shim = raw.read_bytes()
    check_shim(shim, size, crc)
    return shim


def check_shim(shim, size, crc):
    require(len(shim) == PAGE and shim[56:60] == b'ARMd' and
            struct.unpack_from('<QQ',shim,8) == (FD_BASE, PAGE + FD_SIZE + size),
            'BootShim ARM64 header mismatch')
    require(shim[-24:] == struct.pack('<8sQII', b'NX72SHM1', size, crc, crc ^ 0xffffffff),
            'BootShim embedded FAT length/CRC mismatch')


def board_header():
    data = tomllib.loads(CONFIG.read_text())['boot_image']
    major, minor, patch = map(int, data['os_version'].split('.'))
    year, month = map(int, data['os_patch_level'].split('-'))
    version = (major<<25) | (minor<<18) | (patch<<11) | ((year-2000)<<4) | month
    h = bytearray(PAGE)
    struct.pack_into('<8sIIII', h, 0, b'ANDROID!', 0, 0, version, HEADER)
    struct.pack_into('<I', h, 40, 4)
    return bytes(h)


def check_header(h):
    require(len(h) >= HEADER and h[:8] == b'ANDROID!' and
            struct.unpack_from('<I',h,20)[0] == HEADER and struct.unpack_from('<I',h,40)[0] == 4,
            'expected Android boot v4/1584')
    require(struct.unpack_from('<I',h,12)[0] == 0 and struct.unpack_from('<I',h,1580)[0] == 0,
            'NX721J embedded mode requires empty ramdisk and signature fields')


def check_dtb(data):
    if data:
        require(len(data)>=40 and data[:4] == b'\xd0\x0d\xfe\xed' and
                struct.unpack_from('>I',data,4)[0] == len(data), 'expected one complete FDT')
        require(sha(data) != 'e694b5715e2f23ee0906f37c1b111fa3045cb21ef4356ed1a7cac834d68cdca3',
                'refusing giulia placeholder DTB')


def inspect(image):
    check_header(image)
    n = struct.unpack_from('<I',image,8)[0]
    require(0 < n and len(image) == PAGE + ((n+PAGE-1)//PAGE)*PAGE and
            not any(image[PAGE+n:]) and not any(image[HEADER:PAGE]), 'boot v4 size/padding mismatch')
    stream = zlib.decompressobj(31)
    blob = stream.decompress(image[PAGE:PAGE+n], END-START+1)
    require(stream.eof and PAGE+FD_SIZE < len(blob) <= END-START, 'invalid gzip extent')
    dtb = stream.unused_data
    check_dtb(dtb)
    shim = blob[:PAGE]
    fd = blob[PAGE:PAGE+FD_SIZE]
    fat = memoryview(blob)[PAGE+FD_SIZE:]
    crc = zlib.crc32(fat)
    check_shim(shim,len(fat),crc)
    check_fat(fat)
    return dict(format='NX72PLD1', header_version=4, android_ramdisk_bytes=0,
                image_sha256=sha(image), image_bytes=len(image), embedded_bytes=len(blob),
                fd_sha256=sha(fd), shim_sha256=sha(shim), fat_bytes=len(fat),
                fat_crc32=f'{crc:08x}', fat_sha256=sha(fat), appended_dtb_sha256=sha(dtb) if dtb else None,
                driver_order=check_fd(fd), verified_components=list(REQUIRED), hardware_tested=False)


def package(fd_path, fat_path, stock, dtb_path, output):
    inputs = {p.resolve() for p in (fd_path, fat_path, stock, dtb_path) if p}
    require(not inputs.intersection({output.resolve(),Path(str(output)+'.json').resolve()}),
            'output would overwrite an input')
    if stock:
        with stock.open('rb') as f:
            header = f.read(HEADER)
    else:
        header = board_header()[:HEADER]
    check_header(header)
    fd = fd_path.read_bytes()
    check_fd(fd)
    dtb = dtb_path.read_bytes() if dtb_path else b''
    require(not dtb_path or dtb, 'empty DTB')
    check_dtb(dtb)
    require(fat_path.stat().st_size <= MAX_FAT, 'FAT exceeds reserved window')
    fat = fat_path.read_bytes()
    check_fat(fat)
    mode = check_menu(fat_path)
    shim = compile_shim(len(fat), zlib.crc32(fat))
    kernel = gzip.compress(shim + fd + fat, mtime=0) + dtb
    h = bytearray(header.ljust(PAGE, b'\0'))
    struct.pack_into('<I',h,8,len(kernel))
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp)/'boot.img'
        candidate.write_bytes(bytes(h) + kernel + b'\0'*(-len(kernel)%PAGE))
        report = inspect(candidate.read_bytes())
        require((report['fd_sha256'],report['fat_sha256'],report['shim_sha256'],report['appended_dtb_sha256'])
                == (sha(fd),sha(fat),sha(shim),sha(dtb) if dtb else None), 'round trip failed')
        report.update(mode=mode, header_source='stock' if stock else 'board-config')
        meta = candidate.with_suffix('.img.json')
        meta.write_text(json.dumps(report,indent=2)+'\n')
        os.replace(candidate, output)
        os.replace(meta, Path(str(output)+'.json'))
    return report

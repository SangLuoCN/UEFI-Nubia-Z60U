"""只读检查 NX721J boot v4，区分内嵌 FAT 和旧版 Android ramdisk。"""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import re
import struct
import sys
from uuid import UUID
import zlib

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "Platforms/ZTE/nx721jPkg"
IDENTITY = PKG / "Drivers/Nx721jBootMemoryDxe/Nx721jPayloadIdentity.h"
GUIDED = UUID("ee4e5898-3914-4259-9d6e-dc7bd79403cf").bytes_le
DRIVERS = {
    "Nx721jBootMemoryDxe": UUID("9e4a3b1d-7f8a-4b36-9d25-6c8f2a1e40b7").bytes_le,
    "Nx721jStage1Dxe": UUID("9d4d4c4c-4d28-4f6b-8a65-c5d28fe2cf7a").bytes_le,
}
GIULIA = "e694b5715e2f23ee0906f37c1b111fa3045cb21ef4356ed1a7cac834d68cdca3"


def expected(header):
    text = header.read_text(encoding="utf-8")
    def value(k):
        m = re.search(r'^#define\s+NX721J_PAYLOAD_' + k + r'\s+(0[xX][0-9a-fA-F]+|[0-9]+|"[^"]*")', text, re.M)
        if not m:
            raise ValueError(f"头文件缺少 {k}")
        return m[1]
    return int(value("BYTES"), 0), int(value("CRC32"), 0), value("FAT_LABEL").strip('"').encode('ascii')


def align(n):
    return (n + 4095) & ~4095


def find_drivers(fd):
    """只识别此板 FDF 使用的 LZMA GUIDED 段。GUID 命中仅作线索。"""
    at = fd.find(GUIDED)
    # The first occurrence in a real FD can be a literal inside SEC.
    while at >= 0 and (at < 4 or fd[at - 1] != 2):
        at = fd.find(GUIDED, at+1)
    if at < 4 or at + 20 > len(fd):
        return None
    hdr = 8 if fd[at-8:at-4] == b'\xff\xff\xff\x02' else 4
    if fd[at-hdr+3] != 2:
        return None
    offset = struct.unpack_from("<H", fd, at+16)[0]
    start = at - hdr + offset
    if offset < hdr + 20 or start >= len(fd):
        return None
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 << 20)
        data = decoder.decompress(fd[start:], max_length=32 << 20)
    except lzma.LZMAError:
        return None
    if not decoder.eof or b"_FVH" not in data:
        return None
    return {name: guid in data for name, guid in DRIVERS.items()}


def read_boot(path):
    with path.open("rb") as f:
        hdr = f.read(4096)
        if len(hdr) != 4096 or hdr[:8] != b"ANDROID!":
            raise ValueError("需要 NX721J Android boot v4 镜像，不能传裸 FAT 或 vendor_boot")
        kernel, size, _, hsize = struct.unpack_from("<4I", hdr, 8)
        if hsize != 1584 or struct.unpack_from("<I", hdr, 40)[0] != 4:
            raise ValueError("只支持 header v4 / 1584")
        sig = struct.unpack_from("<I", hdr, 1580)[0]
        start = 4096 + align(kernel)
        if not kernel or start + align(size) + sig > path.stat().st_size:
            raise ValueError("镜像截断或 kernel 长度为零")
        print(f"boot v4  kernel={kernel}  ramdisk_offset={start:#x}  ramdisk={size}")
        if kernel <= 16 << 20:
            decoder = zlib.decompressobj(31)
            try:
                blob = decoder.decompress(f.read(kernel), 16 << 20)
            except zlib.error:
                blob = b""
            if decoder.eof and len(blob) >= 0x300000:
                if hashlib.sha256(decoder.unused_data).hexdigest() == GIULIA:
                    print("警告  追加 DTB 与仓库 giulia 占位文件完全相同")
                drivers = find_drivers(blob[-0x300000:])
                if drivers is not None:
                    for name, found in drivers.items():
                        print(f"FVMAIN  {name}  " + ("找到 GUID" if found else "没有找到 GUID"))
                    if not drivers["Nx721jBootMemoryDxe"]:
                        print("警告  先检查 FDF 配置和 FVMAIN.inf，当前路径可能缺内存盘驱动")
                else:
                    print("FVMAIN 未解析，请从本次构建的 FVMAIN.inf 确认驱动")
            else:
                print("无法按 gzip(Shim + 3 MiB FD) 解析，未检查固件")
        else:
            print("kernel 超过此诊断工具的固件扫描上限，未检查固件")
        f.seek(start)
        sector = f.read(min(512, size))
        f.seek(start)
        crc, left = 0, size
        while left:
            block = f.read(min(1 << 20, left))
            if not block:
                raise ValueError("ramdisk 截断")
            crc = zlib.crc32(block, crc)
            left -= len(block)
        return size, crc, sector


def check(path, header):
    if path.suffix.lower() == ".json":
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("format") == "NX72PLD1":
            print("内嵌 FAT 打包报告，未核验镜像，请传入 .img 文件")
            return 1
        size = int(report["ramdisk_bytes"])
        crc = int(str(report["ramdisk_crc32"]), 16)
        sector = None
        print("仅比对打包报告，未核验镜像字节、FAT 和固件")
    else:
        with path.open("rb") as f:
            page = f.read(4096)
            packed = f.read(8192)
        if len(page) == 4096 and page[:8] == b"ANDROID!" and not any(page[12:16]) and packed.startswith(b"\x1f\x8b"):
            shim = zlib.decompressobj(31).decompress(packed, 4096)
            if shim[4072:4080] == b"NX72SHM1":
                sys.path.insert(0, str(ROOT/"scripts"))
                import nx721j_embedded
                print(json.dumps(nx721j_embedded.inspect(path.read_bytes()), indent=2))
                return 0
        size, crc, sector = read_boot(path)
    length, checksum, label = expected(header)
    print(f"头文件  bytes={length}  CRC32={checksum:08X}")
    print(f"内存盘  bytes={size}  CRC32={crc:08X}")
    issues = []
    if size != length:
        issues.append("大小不符")
    if crc != checksum:
        issues.append("CRC32 不符")
    if sector is not None:
        if len(sector) != 512:
            issues.append("没有完整 FAT 引导扇区，检查是否只打了空盘或 dummy")
        else:
            fields = [
                (sector[510:512] == b"\x55\xaa", "引导扇区签名"),
                (sector[11:13] == b"\x00\x02", "扇区大小"),
                (sector[82:90] == b"FAT32   ", "FAT32 标志"),
                (sector[71:82] == label, "卷标"),
                (struct.unpack_from("<I", sector, 32)[0] * 512 == length, "FAT 声明容量"),
            ]
            issues.extend(name + "不符" for ok, name in fields if not ok)
    if issues:
        print("不匹配  " + "，".join(issues))
        return 1
    print("内存盘与给定头文件的已检查字段一致。仍需核对固件版本、ABL 落点、驱动调度和文件系统。")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="最终 boot.img 或 package-nx721j-payload-v4.py 写出的 .img.json")
    parser.add_argument("--identity", type=Path, default=IDENTITY, help="构建该 FD 时使用的 Nx721jPayloadIdentity.h")
    args = parser.parse_args()
    try:
        sys.exit(check(args.image, args.identity))
    except (ValueError, OSError, KeyError, TypeError, struct.error, zlib.error, lzma.LZMAError) as exc:
        sys.exit(f"无法检查  {exc}")

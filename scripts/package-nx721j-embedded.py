#!/usr/bin/env python3
"""Build or inspect an NX721J Stage 1 boot v4 image with embedded UniXNU FAT."""
import argparse
import json
import lzma
from pathlib import Path
import subprocess
import zlib
from nx721j_embedded import inspect, package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(required=True, dest='command')
    build = cmd.add_parser('build')
    for flag in ('fd','payload','output'):
        build.add_argument('--'+flag,type=Path,required=True)
    group = build.add_mutually_exclusive_group(required=True)
    group.add_argument('--stock-header', type=Path, help='NX721J stock boot v4 header or boot image')
    group.add_argument('--board-header', action='store_true', help='use nx721j.toml version and patch level')
    build.add_argument('--dtb', type=Path, help='optional matching NX721J DTB after gzip, default none')
    cmd.add_parser('inspect').add_argument('image',type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'inspect':
            result = inspect(args.image.read_bytes())
        else:
            result = package(args.fd,args.payload,args.stock_header,args.dtb,args.output)
    except (OSError, ValueError, subprocess.CalledProcessError, lzma.LZMAError, zlib.error) as e:
        parser.error(str(e))
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()

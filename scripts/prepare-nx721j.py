#!/usr/bin/env python3
"""Prepare the pinned, source-only Stage 1 dependencies. No phone access."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
BOARD = Path(os.environ.get('NX721J_BOARD_ROOT', ROOT.parent/'UniXNU-Nubia-Z60U')).resolve()
UNIXNU = Path(os.environ.get('UNIXNU_ROOT', ROOT.parent/'UniXNU')).resolve()
MU = ROOT/'Mu_Basecore'
BASE = 'cfb93724a06ff86ff5ba971413368a7809ee42a5'
CORE = 'd1559e69a1c181e68ecfe70a721bc0a436caf2e7'
DARWIN = '85332b317ee80898fc78939ea64e6ca52d3837a3'
FIRMWARE_MODULES = ('Mu_Basecore', 'Common/Mu', 'Common/Mu_OEM_Sample',
                    'Silicium-ACPI', 'Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl')
MU_MODULES = ('BaseTools/Source/C/BrotliCompress/brotli',
              'MdeModulePkg/Library/BrotliCustomDecompressLib/brotli',
              'MdeModulePkg/Universal/RegularExpressionDxe/oniguruma',
              'MdePkg/Library/BaseFdtLib/libfdt', 'MdePkg/Library/MipiSysTLib/mipisyst',
              'SecurityPkg/DeviceSecurity/SpdmLib/libspdm')


def git(root, *args):
    return subprocess.check_output(
        ['git', '-C', root, '-c', 'core.longpaths=true', '-c', 'core.autocrlf=false',
         '-c', 'submodule.recurse=false', *args], text=True, encoding='utf-8').strip()


def revision(path):
    return git(path, 'rev-parse', 'HEAD') if (path/'.git').exists() else None


def check_pin(label, actual, expected):
    if actual != expected:
        raise ValueError(f'{label}: expected {expected}, found {actual}. '
                         'Keep your previous checkout and use a fresh directory.')


def modules(repo, paths, offline):
    for path in paths:
        target = repo/path
        expected = git(repo, 'rev-parse', f'HEAD:{path}')
        actual = revision(target)
        if actual is None and not offline:
            print(f'Fetching {path} at {expected}', flush=True)
            git(repo, 'submodule', 'update', '--init', '--depth', '1', '--', path)
            actual = revision(target)
        check_pin(path, actual, expected)


def prepare(offline=False):
    if not (BOARD/'scripts/build-nx721j-payload.py').is_file():
        raise ValueError(f'Clone UniXNU-Nubia-Z60U next to the firmware repository: {BOARD}')
    lock = tomllib.loads((BOARD/'unixnu.lock').read_text(encoding='utf-8'))
    check_pin('device edk2 lock', lock['source']['edk2']['commit'], BASE)
    check_pin('firmware Mu_Basecore gitlink', git(ROOT, 'rev-parse', 'HEAD:Mu_Basecore'), BASE)
    modules(ROOT, FIRMWARE_MODULES, offline)
    modules(MU, MU_MODULES, offline)
    if not UNIXNU.exists() and not offline:
        UNIXNU.mkdir(parents=True)
        git(UNIXNU, 'init', '-q')
        git(UNIXNU, 'remote', 'add', 'origin', 'https://github.com/UniXNU/UniXNU.git')
    if (UNIXNU/'.git').exists() and not offline:
        # A failed initial fetch can be retried. Never switch an existing checkout.
        head = subprocess.run(['git', '-C', UNIXNU, 'rev-parse', '--verify', '-q', 'HEAD'],
                              stdout=subprocess.DEVNULL)
        if head.returncode != 0:
            if git(UNIXNU, 'status', '--porcelain') or git(UNIXNU, 'remote', 'get-url', 'origin') != 'https://github.com/UniXNU/UniXNU.git':
                raise ValueError(f'Unexpected existing directory: {UNIXNU}')
            git(UNIXNU, 'fetch', '--depth', '1', 'origin', CORE)
            git(UNIXNU, 'checkout', '--detach', CORE)
    check_pin('UniXNU', revision(UNIXNU), CORE)
    check_pin('DarwinBoot gitlink', git(UNIXNU, 'rev-parse', 'HEAD:drivers/DarwinBoot'), DARWIN)
    modules(UNIXNU, ('drivers/DarwinBoot',), offline)
    print(f'NX721J Stage 1 dependencies OK: Mu {BASE[:12]}, UniXNU {CORE[:12]}, DarwinBoot {DARWIN[:12]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='verify existing checkouts without fetching')
    try:
        prepare(parser.parse_args().offline)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))

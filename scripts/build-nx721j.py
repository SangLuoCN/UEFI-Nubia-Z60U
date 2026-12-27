#!/usr/bin/env python3
"""Build a source-only NX721J Stage 1 FD and both FAT menu images. No USB."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from nx721j_embedded import check_fd, package, sha

ROOT = Path(__file__).resolve().parents[1]
BOARD = Path(os.environ.get("NX721J_BOARD_ROOT", ROOT.parent / "UniXNU-Nubia-Z60U")).resolve()
CORE = Path(os.environ.get("UNIXNU_ROOT", ROOT.parent / "UniXNU")).resolve()
MU = ROOT / "Mu_Basecore"
FD = ROOT / "Build/nx721jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd"
OUT = ROOT / "Build/nx721j-stage1"
PATCHES = ("AsmMacroLib", "Auth-Service", "Boot-Manager", "Gic-Spurious", "Timer", "Usb-Bus")


def run(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def python(script, *args):
    run(sys.executable, "-B", script, *args)


def windows_firmware(jobs):
    # Run from the Visual Studio x64 Native Tools prompt. Keep paths passed to
    # generated makefiles unquoted by resolving the tools through PATH.
    if any(not p.as_posix().isascii() or " " in str(p) for p in (ROOT, CORE)):
        sys.exit(r"Use a short ASCII checkout path without spaces, e.g. C:\nx")
    tools = MU / "BaseTools"
    conf = ROOT / "Build/nx721j-embedded-conf"
    clang = Path(os.environ.get("CLANG_BIN") or r"C:\Program Files\LLVM\bin")
    search = [Path(sys.executable).parent, tools/"Bin/Win64", tools/"BinWrappers/WindowsLike", clang]
    packages = [CORE/"package", CORE/"drivers/DarwinBoot", ROOT/"Platforms/ZTE",
                ROOT/"Common/Mu", ROOT/"Common/Mu_OEM_Sample", MU,
                ROOT/"Silicon/Qualcomm", ROOT/"Silicon/Silicium", ROOT/"Silicium-ACPI",
                ROOT/"Silicium-ACPI/Platforms/ZTE", ROOT/"Silicium-ACPI/Silicon/Qualcomm"]
    os.environ.update(
        PATH=os.pathsep.join([*map(str, search), os.environ['PATH']]),
        WORKSPACE=str(ROOT), EDK_TOOLS_PATH=str(tools), BASE_TOOLS_PATH=str(tools),
        EDK2_PATH=str(MU), CONF_PATH=str(conf), HOST_ARCH="X64",
        PYTHON_COMMAND="python", PYTHONPATH=str(tools/"Source/Python"),
        PACKAGES_PATH=os.pathsep.join(map(str, packages)),
        CLANG_BIN="", CLANG_HOST_BIN="n",  # tools_def.template appends 'make'
        VSLANG="1033",
    )
    required = ['cl', 'nmake', 'clang', 'llvm-lib', 'lld-link', 'llvm-rc', 'llvm-nm', 'llvm-objcopy']
    missing = [name for name in required if not shutil.which(name)]
    if missing:
        sys.exit("Use x64 Native Tools Command Prompt and install LLVM. Missing: "+", ".join(missing))
    conf.mkdir(parents=True, exist_ok=True)
    for name in ("target", "build_rule", "tools_def"):
        shutil.copyfile(tools/f"Conf/{name}.template", conf/f"{name}.txt")
    run("nmake.exe", "/nologo", cwd=tools/"Source/C")
    applied = []
    try:
        for name in PATCHES:
            patch = ROOT / f"Resources/MuPatches/{name}.patch"
            if subprocess.run(["git", "apply", "--reverse", "--check", patch],
                              cwd=MU, stderr=subprocess.DEVNULL).returncode == 0:
                continue
            run("git", "apply", "--whitespace=nowarn", patch, cwd=MU)
            applied.append(patch)
        defines = ["FD_BASE=0xA7100000", "FD_SIZE=0x300000", "FD_BLOCKS=0x300",
                   "MEMORY_PROTECTION=TRUE", "SHIP_MODE=FALSE", "DEVICE_MODEL=0",
                   "ENABLE_SECUREBOOT=0", "NX721J_VENDOR_HW=0", "NX721J_UFS_TEST=0",
                   "NX721J_ZTE_CONFIG=0", "NX721J_STOCK_RUNTIME=0", "NX721J_EMBEDDED=1"]
        python(tools/"Source/Python/build/build.py", "-p", "Platforms/ZTE/nx721jPkg/nx721j.dsc",
               "-a", "AARCH64", "-t", "CLANGPDB", "-b", "DEBUG", "-n", str(jobs),
               *[arg for definition in defines for arg in ("-D", definition)])
    finally:
        for patch in reversed(applied):
            run("git", "apply", "--reverse", "--whitespace=nowarn", patch, cwd=MU)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="verify local dependencies only")
    parser.add_argument("--prepare-only", action="store_true", help="prepare and verify the pinned sources")
    parser.add_argument("--test", action="store_true", help="run host tests after packaging")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    os.environ.update(PYTHONUTF8="1", JOBS=str(args.jobs), NX721J_FAT_BACKEND="python")
    python("scripts/prepare-nx721j.py", *(["--offline"] if args.offline else []))
    if args.prepare_only:
        return
    import pyfatfs.PyFatFS  # fail before building if requirements are missing
    if os.name == "nt":
        windows_firmware(args.jobs)
    else:
        run("bash", "scripts/build-nx721j-embedded.sh")
    check_fd(FD.read_bytes())
    print("Verified NX721J FD", FD, sha(FD.read_bytes()), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (64, 192):
        fat = OUT / f"menu-{size}.fat"
        image = OUT / f"NX721J-menu-{size}.img"
        python(BOARD/"scripts/build-nx721j-payload.py", "--menu-only", "--size-mib",
               str(size), "--output", fat)
        report = package(FD, fat, None, None, image)
        if report['mode'] != 'menu-only' or report['fat_bytes'] != size << 20:
            sys.exit("Incorrect menu payload")
        print("Verified", image, report["image_sha256"], flush=True)
    if args.test:
        for script in ("check-nx721j-board.py", "test-nx721j-defconfig.py",
                       "test-nx721j-payload-validation.py"):
            python(BOARD/"scripts"/script)
        for script in ("scripts/test-nx721j-embedded.py", "tools/test_check_nx721j_boot.py",
                       "tools/test_nx721j_fastboot.py"):
            python(script)


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, ValueError, OSError) as exc:
        sys.exit(f"Build failed: {exc}")

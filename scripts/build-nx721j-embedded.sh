#!/usr/bin/env bash
# Native macOS/Linux Stage 1 build. No network access or device commands.
set -euo pipefail
cd "$(dirname "$0")/.."
export WORKSPACE="$PWD"
export UNIXNU_ROOT="${UNIXNU_ROOT:-$WORKSPACE/../UniXNU}"
export EDK_TOOLS_PATH="$WORKSPACE/Mu_Basecore/BaseTools"
export CONF_PATH="$WORKSPACE/Build/nx721j-embedded-conf"
export PYTHON_COMMAND=python3
export PYTHONPATH="$EDK_TOOLS_PATH/Source/Python${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$EDK_TOOLS_PATH/Source/C/bin:$EDK_TOOLS_PATH/BinWrappers/PosixLike:$PATH"
export PACKAGES_PATH="$UNIXNU_ROOT/package:$UNIXNU_ROOT/drivers/DarwinBoot:$WORKSPACE/Platforms/ZTE:$WORKSPACE/Common/Mu:$WORKSPACE/Common/Mu_OEM_Sample:$WORKSPACE/Mu_Basecore:$WORKSPACE/Silicon/Qualcomm:$WORKSPACE/Silicon/Silicium:$WORKSPACE/Silicium-ACPI:$WORKSPACE/Silicium-ACPI/Platforms/ZTE:$WORKSPACE/Silicium-ACPI/Silicon/Qualcomm"
jobs="${JOBS:-6}"
for exe in clang llvm-lib lld-link llvm-rc; do
    command -v "${CLANG_BIN:-}$exe" >/dev/null || { echo "Missing $exe. Set CLANG_BIN to an LLVM bin/ directory." >&2; exit 1; }
done
for file in "$EDK_TOOLS_PATH/Conf/tools_def.template" "$UNIXNU_ROOT/package/UniXNUPkg/UniXNUPkg.dec" \
            "$UNIXNU_ROOT/drivers/DarwinBoot/DarwinBootPkg/Driver/DarwinBoot.inf" \
            Mu_Basecore/MdePkg/Library/BaseFdtLib/libfdt/libfdt/fdt.c; do
    test -f "$file" || { echo "Missing input: $file" >&2; exit 1; }
done
case "$(git -C Mu_Basecore rev-parse HEAD)" in
    8cc5ccf60fce1949b2277dc97daacf4a8656952f|cfb93724a06ff86ff5ba971413368a7809ee42a5) ;;
    *) echo "Unexpected Mu_Basecore revision. See docs/NX721J-embedded.md." >&2; exit 1 ;;
esac
mkdir -p "$CONF_PATH"
for name in target build_rule tools_def; do
    cp "$EDK_TOOLS_PATH/Conf/$name.template" "$CONF_PATH/$name.txt"
done
make -C "$EDK_TOOLS_PATH/Source/C" -j"$jobs"
applied=()
restore_patches() {
    local i
    for (( i=${#applied[@]}-1; i>=0; --i )); do
        git -C Mu_Basecore apply -R --whitespace=nowarn "${applied[i]}"
    done
}
trap restore_patches EXIT
for name in AsmMacroLib Auth-Service Boot-Manager Gic-Spurious Timer Usb-Bus; do
    p="$WORKSPACE/Resources/MuPatches/$name.patch"
    if git -C Mu_Basecore apply -R --check "$p" >/dev/null 2>&1; then
        continue
    fi
    git -C Mu_Basecore apply --whitespace=nowarn "$p"
    applied+=("$p")
done
build -p Platforms/ZTE/nx721jPkg/nx721j.dsc -a AARCH64 -t CLANGPDB -b DEBUG -n "$jobs" \
    -D FD_BASE=0xA7100000 -D FD_SIZE=0x300000 -D FD_BLOCKS=0x300 \
    -D MEMORY_PROTECTION=TRUE -D SHIP_MODE=FALSE -D DEVICE_MODEL=0 -D ENABLE_SECUREBOOT=0 \
    -D NX721J_VENDOR_HW=0 -D NX721J_UFS_TEST=0 -D NX721J_ZTE_CONFIG=0 \
    -D NX721J_STOCK_RUNTIME=0 -D NX721J_EMBEDDED=1
python3 -B - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,"scripts")
from nx721j_embedded import check_fd, sha
fd = Path("Build/nx721jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd").read_bytes()
print("Checked Stage 1 firmware", sha(fd), check_fd(fd))
PY

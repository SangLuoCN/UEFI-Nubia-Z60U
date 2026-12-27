#!/usr/bin/env bash
# Run from this workspace. Host-only. No USB or adb operations.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
fw="$root"
board="${NX721J_BOARD_ROOT:-$root/../UniXNU-Nubia-Z60U}"
out="$root/Z60U-output"
scratch="$root/.local-build"
if [[ -x "$scratch/venv/bin/python3" ]]; then
    export PATH="$scratch/venv/bin:$PATH"
fi
export PATH="/opt/homebrew/opt/llvm/bin:$PATH"
mkdir -p "$out" "$scratch"
fd="$fw/Build/nx721jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd"
pack="$fw/scripts/package-nx721j-embedded.py"
case "${1:-help}" in
    firmware)
        bash "$fw/scripts/build-nx721j-embedded.sh" >"$scratch/native.log" 2>&1 || {
            tail -30 "$scratch/native.log" >&2
            exit 1
        }
        tail -9 "$scratch/native.log"
        ;;
    menu)
        shift
        size="${1:-64}"
        [[ "$size" == 64 || "$size" == 192 ]] || { echo "Choose 64 or 192 MiB." >&2; exit 2; }
        if (( $# )); then shift; fi
        header=(--board-header)
        if (( $# )); then header=("$@"); fi
        fat="$scratch/menu$size.img"
        python3 -B "$board/scripts/build-nx721j-payload.py" --menu-only --size-mib "$size" --output "$fat"
        python3 -B "$pack" build --fd "$fd" --payload "$fat" "${header[@]}" \
            --output "$out/NX721J-menu-$size.img"
        ;;
    passive)
        shift
        if [[ ! -f inputs/nx721j-passive-ufs.img || ! -f inputs/boot.header.bin ]]; then
            echo "Need inputs/nx721j-passive-ufs.img and inputs/boot.header.bin" >&2
            exit 2
        fi
        python3 -B "$pack" build --fd "$fd" --payload inputs/nx721j-passive-ufs.img \
            --stock-header inputs/boot.header.bin --output "$out/NX721J-passive.img" "$@"
        ;;
    test)
        python3 -B tools/test_nx721j_fastboot.py
        python3 -B "$fw/scripts/test-nx721j-embedded.py"
        python3 -B "$board/scripts/check-nx721j-board.py"
        python3 -B "$board/scripts/test-nx721j-defconfig.py"
        python3 -B "$board/scripts/test-nx721j-payload-validation.py"
        python3 -B tools/test_check_nx721j_boot.py
        ;;
    emulate)
        for size in 64 192; do
            python3 -B "$fw/scripts/test-nx721j-handoff.py" "$out/NX721J-menu-$size.img"
        done
        ;;
    *)
        echo 'usage: tools/nx721j-stage1.sh firmware | menu [64|192 [--stock-header PATH | --board-header] [--dtb PATH]] | passive [--dtb PATH] | test | emulate'
        exit 2
        ;;
esac

#!/usr/bin/env bash
# Полная сборка загрузочного образа ИИ-ОС (итерация 2) на Linux-машине с sudo (Debian/Ubuntu).
#   build-all.sh [--work DIR] [--kernel-version 6.18.65] [--size-gb 120] [--sign KEYS_DIR]
# Результат в WORK/out: BOOTX64.EFI, aios-boot.vhdx (Hyper-V Gen2), aios-boot.qcow2 (QEMU), kernel.config, SHA256SUMS
# Модель не входит в образ: при первой загрузке aiosd сам ставит резервную (Qwen3-1.7B Q4_K_M) в /models.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
WORK="${PWD}/aios-img"; KVER="6.18.65"; SIZE=120; SIGN=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --work) WORK="$2"; shift 2;; --kernel-version) KVER="$2"; shift 2;; --size-gb) SIZE="$2"; shift 2;;
    --sign) SIGN="$(readlink -f "$2")"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;;
  esac
done
mkdir -p "$WORK/src" "$WORK/out"; WORK="$(readlink -f "$WORK")"
if [[ "${AIOS_SKIP_APT:-0}" != 1 ]]; then
  sudo apt-get install -y -qq make gcc flex bison bc libelf-dev libssl-dev cpio xz-utils zstd \
    dosfstools mtools gdisk btrfs-progs qemu-utils sbsigntool openssl >/dev/null
fi
"$HERE/alpine-env.sh" --dir "$WORK/alpine"
# llama.cpp: закреплённый коммит + patches/llama.cpp; пересборка, только если коммит или патчи изменились
"$HERE/build-llama.sh" --alpine "$WORK/alpine"
[[ -d "$WORK/src/linux-$KVER" ]] || {
  "$REPO/scripts/download-kernel.sh" --dest "$WORK/src" --version "$KVER"
  tar xf "$WORK/src/linux-$KVER.tar.xz" -C "$WORK/src"; }
"$HERE/build-initramfs.sh" --alpine "$WORK/alpine" --out "$WORK/initramfs.cpio"
"$HERE/build-kernel.sh" --src "$WORK/src/linux-$KVER" --out "$WORK/out" --initramfs "$WORK/initramfs.cpio"
EFI="$WORK/out/BOOTX64.EFI"
ESPX=()
if [[ -n "$SIGN" ]]; then
  # \EFI\BOOT\BOOTX64.EFI остаётся неподписанным ядром (Secure Boot выкл), рядом — цепочка для SB:
  # \EFI\AIOS-SB\shimx64.efi (Microsoft UEFI CA) -> grubx64.efi (наше ядро, подпись DB.key) + mmx64.efi
  rm -rf "$WORK/shim" "$WORK/espx"
  "$HERE/sign-efi.sh" --keys "$SIGN" --efi "$EFI" --out "$WORK/out/BOOTX64.signed.EFI" --shim-dir "$WORK/shim"
  mkdir -p "$WORK/espx/EFI/AIOS-SB"
  cp "$WORK/shim/EFI/BOOT/BOOTX64.EFI" "$WORK/espx/EFI/AIOS-SB/shimx64.efi"
  cp "$WORK/shim/EFI/BOOT/grubx64.efi" "$WORK/shim/EFI/BOOT/mmx64.efi" "$WORK/espx/EFI/AIOS-SB/"
  cp "$WORK/shim/AIOS-DB.cer" "$WORK/espx/"
  ESPX=(--esp-extra "$WORK/espx")
fi
"$HERE/make-disk.sh" --efi "$EFI" --size-gb "$SIZE" --raw-out "$WORK/disk.raw" --out "$WORK/out/aios-boot.vhdx" "${ESPX[@]}"
qemu-img convert -f raw -O qcow2 "$WORK/disk.raw" "$WORK/out/aios-boot.qcow2"; rm -f "$WORK/disk.raw"
(cd "$WORK/out" && sha256sum BOOTX64*.EFI aios-boot.vhdx > SHA256SUMS)
ls -lh "$WORK/out"

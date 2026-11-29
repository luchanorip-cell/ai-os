#!/usr/bin/env bash
# Сборка ядра ИИ-ОС (Linux 6.18 LTS) с EFI stub, встроенным initramfs и cmdline.
# Использование:
#   build-kernel.sh --src DIR [--out DIR] [--initramfs FILE] [--cmdline "..."] [--jobs N]
# Результат: OUT/BOOTX64.EFI (bzImage, грузится UEFI напрямую) и OUT/kernel.config.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC=""; OUT="$(readlink -m out)"; INITRAMFS=""; JOBS="$(nproc)"
CMDLINE="console=ttyS0,115200 console=tty1 loglevel=6 aios.root=LABEL=aios-data"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --src) SRC="$(readlink -f "$2")"; shift 2;;
    --out) OUT="$(readlink -m "$2")"; shift 2;;
    --initramfs) INITRAMFS="$(readlink -f "$2")"; shift 2;;
    --cmdline) CMDLINE="$2"; shift 2;;
    --jobs) JOBS="$2"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;;
  esac
done
[[ -d "$SRC" ]] || { echo "Нужен --src с исходниками ядра (scripts/download-kernel.sh)" >&2; exit 2; }
mkdir -p "$OUT"
cd "$SRC"
if [[ ! -f .config ]]; then
  make -s x86_64_defconfig
fi
scripts/kconfig/merge_config.sh -m -O . .config "$HERE/kernel.fragment" >/dev/null
scripts/config --set-str CMDLINE "$CMDLINE"
if [[ -n "$INITRAMFS" ]]; then
  scripts/config --set-str INITRAMFS_SOURCE "$INITRAMFS" --enable INITRAMFS_COMPRESSION_ZSTD
else
  scripts/config --set-str INITRAMFS_SOURCE ""
fi
make -s olddefconfig
# Проверка: обязательные опции действительно включены после olddefconfig
missing=0
while IFS='=' read -r k v; do
  [[ "$k" =~ ^CONFIG_ ]] || continue
  [[ "$v" == "n" || "$v" == \"* ]] && continue
  if ! grep -qx "$k=$v" .config; then echo "ВНИМАНИЕ: $k=$v не применилось" >&2; missing=1; fi
done < "$HERE/kernel.fragment"
make -j"$JOBS" bzImage
cp arch/x86/boot/bzImage "$OUT/BOOTX64.EFI"
cp .config "$OUT/kernel.config"
echo "Ядро: $(make -s kernelrelease)  $(du -h "$OUT/BOOTX64.EFI" | cut -f1)  -> $OUT/BOOTX64.EFI"
[[ $missing -eq 0 ]] || echo "Часть опций фрагмента не применилась (см. выше)." >&2

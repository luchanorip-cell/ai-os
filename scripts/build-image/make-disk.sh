#!/usr/bin/env bash
# Диск ИИ-ОС для UEFI (Hyper-V Gen2 / QEMU+OVMF): GPT,
#   p1 ESP FAT32 256 МиБ: \EFI\BOOT\BOOTX64.EFI (ядро EFI stub со встроенным initramfs и cmdline)
#   p2 btrfs, метка aios-data: данные, конфиг, журнал, sysroot apk, снапшоты, веса (@models)
# Использование: make-disk.sh --efi BOOTX64.EFI --out aios-boot.vhdx [--size-gb 120] [--raw-out file.raw]
# 120 ГиБ (динамический VHDX, реально занято ~100 МБ) вмещают Qwen3-Next Q4_K_M (48,4 ГБ) + запас.
# Подтомы @, @snapshots, @models создаёт /init при первой загрузке.
# Без root: разделы собираются в отдельных файлах и вклеиваются dd.
set -euo pipefail
EFI=""; OUT=""; SIZE_GB=120; RAW=""; ESPX=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --efi) EFI="$2"; shift 2;;
    --out) OUT="$2"; shift 2;;
    --size-gb) SIZE_GB="$2"; shift 2;;
    --raw-out) RAW="$2"; shift 2;;
    --esp-extra) ESPX="$2"; shift 2;;   # каталог, копируется в корень ESP (например shim-раскладка Secure Boot)
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;;
  esac
done
[[ -f "$EFI" && -n "$OUT" ]] || { echo "Нужны --efi и --out" >&2; exit 2; }
PATH="$PATH:/usr/sbin:/sbin"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
RAW="${RAW:-$W/disk.raw}"
MiB=$((1024*1024)); ESP_MB=512; START_MB=1
TOTAL=$((SIZE_GB*1024*MiB))
truncate -s "$TOTAL" "$RAW"
sgdisk -Z "$RAW" >/dev/null 2>&1 || true
sgdisk -n 1:${START_MB}M:+${ESP_MB}M -t 1:ef00 -c 1:EFI \
       -n 2:0:0 -t 2:8300 -c 2:aios-data "$RAW" >/dev/null
P2_START=$(sgdisk -i 2 "$RAW" | awk '/First sector/ {print $3}')
P2_END=$(sgdisk -i 2 "$RAW" | awk '/Last sector/ {print $3}')
# ESP
truncate -s $((ESP_MB*MiB)) "$W/esp.img"
mkfs.vfat -F 32 -n AIOS-EFI "$W/esp.img" >/dev/null
mmd -i "$W/esp.img" ::/EFI ::/EFI/BOOT
mcopy -i "$W/esp.img" "$EFI" ::/EFI/BOOT/BOOTX64.EFI
printf 'ИИ-ОС: ядро Linux 6.18 (EFI stub) со встроенным initramfs.\r\n' > "$W/readme.txt"
mcopy -i "$W/esp.img" "$W/readme.txt" ::/README.TXT
if [[ -n "$ESPX" ]]; then mcopy -s -o -i "$W/esp.img" "$ESPX"/* ::/; fi
dd if="$W/esp.img" of="$RAW" bs=1M seek=$START_MB conv=notrunc status=none
# btrfs
truncate -s $(( (P2_END-P2_START+1)*512 )) "$W/data.img"
mkfs.btrfs -q -f -L aios-data "$W/data.img"
dd if="$W/data.img" of="$RAW" bs=512 seek="$P2_START" conv=notrunc,sparse status=none
case "$OUT" in
  *.vhdx) qemu-img convert -f raw -O vhdx -o subformat=dynamic "$RAW" "$OUT";;
  *.vhd)  qemu-img convert -f raw -O vpc -o subformat=fixed,force_size "$RAW" "$OUT";;
  *.qcow2) qemu-img convert -f raw -O qcow2 "$RAW" "$OUT";;
  *) cp --sparse=always "$RAW" "$OUT";;
esac
echo "диск: $OUT  ($(du -h "$OUT" | cut -f1) на диске, виртуально ${SIZE_GB} ГиБ)"

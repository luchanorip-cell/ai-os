#!/usr/bin/env bash
# Диск обновления для установленной ИИ-ОС (Hyper-V/QEMU): tar-архив в виде фиксированного VHD.
#   make-update-disk.sh --efi BOOTX64.EFI [--overlay overlay.tar.zst | --sysroot system-desktop.tar.zst]
#                       --name upd20 --out aios-upd20.vhd
# Внутри: go.sh, update-installed.sh, migrate-9router-url.py, BOOTX64.EFI [+ архив], SHA256SUMS (имена без каталогов).
# В ВМ (root): mkdir -p /mnt/upd && tar xf /dev/sdb -C /mnt/upd && sh /mnt/upd/go.sh && reboot
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
EFI=""; EXTRA=""; NAME="upd"; OUT=""
while [[ $# -gt 0 ]]; do
  case "$1" in --efi) EFI="$(readlink -f "$2")"; shift 2;; --overlay|--sysroot) EXTRA="$(readlink -f "$2")"; KIND="$1"; shift 2;;
    --name) NAME="$2"; shift 2;; --out) OUT="$(readlink -m "$2")"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -f "$EFI" && -n "$OUT" ]] || { echo "Нужны --efi и --out" >&2; exit 2; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
cp "$EFI" "$T/BOOTX64.EFI"; cp "$HERE/update-installed.sh" "$HERE/migrate-9router-url.py" "$T/"
FILES=(go.sh update-installed.sh migrate-9router-url.py BOOTX64.EFI)
if [[ -n "$EXTRA" ]]; then
  if [[ "$KIND" == --overlay ]]; then cp "$EXTRA" "$T/overlay.tar.zst"; FILES+=(overlay.tar.zst)
  else cp "$EXTRA" "$T/system-desktop.tar.zst"; FILES+=(system-desktop.tar.zst); fi
fi
cat > "$T/go.sh" <<G
#!/bin/sh
# $NAME: обновление установленной ИИ-ОС (снапшот @, BOOTX64.EFI; прежнее ядро — BOOTX64-LAST.EFI)
set -eu
D="\$(dirname "\$0")"
AIOS_SNAP_REASON=$NAME sh "\$D/update-installed.sh" "\$D"
python3 "\$D/migrate-9router-url.py" || echo "конфиг: перенос адреса 9router пропущен"
cat /etc/aios/llama-version 2>/dev/null || true
sync
G
(cd "$T" && sha256sum "${FILES[@]}" > SHA256SUMS && tar --format=gnu --owner=0 --group=0 -cf "$T/disk.img" SHA256SUMS "${FILES[@]}")
qemu-img convert -f raw -O vpc -o subformat=fixed,force_size=on "$T/disk.img" "$OUT"
tar tvf "$OUT"; sha256sum "$OUT"

#!/usr/bin/env bash
# Сборка базового UEFI-ISO ИИ-ОС: live + установщик, встроенная Qwen3-8B Q4_K_M.
# Qwen3-Next в ISO не входит — докачивается из интернета (установщик/настройки «Модель»/ /model install next).
#
#   make-iso.sh --work /var/aios-iso [--alpine DIR] [--kernel-src DIR] [--version 0.4.0]
#
# Нужны: Alpine-chroot со собранным llama-server (scripts/build-image/alpine-env.sh + build-llama.sh),
# исходники ядра (scripts/download-kernel.sh), модель WORK/models/Qwen3-8B-Q4_K_M.gguf (sha256 сверяется),
# пакеты хоста: grub-efi-amd64-bin xorriso mtools dosfstools zstd. Нужен sudo (cpio с /dev/console, chroot apk).
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"; BI="$REPO/scripts/build-image"
W=/var/aios-iso; ALP=""; KSRC=""; VER=0.4.0
while [[ $# -gt 0 ]]; do
  case "$1" in --work) W="$(readlink -m "$2")"; shift 2;; --alpine) ALP="$(readlink -f "$2")"; shift 2;;
    --kernel-src) KSRC="$(readlink -f "$2")"; shift 2;; --version) VER="$2"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -n "$ALP" && -n "$KSRC" ]] || { echo "Нужны --alpine и --kernel-src" >&2; exit 2; }
MODEL="$W/models/Qwen3-8B-Q4_K_M.gguf"
SHA=$(PYTHONPATH="$REPO" python3 -c 'from aios import model_catalog as m; print(m.MODELS[m.SMALL_ID]["sha256"])')
[[ -f "$MODEL" ]] || { echo "Нет $MODEL (curl -fL -C - -o … $(PYTHONPATH="$REPO" python3 -c 'from aios import model_catalog as m; print(m.hf_url(m.SMALL_ID))'))" >&2; exit 2; }
if [[ ! -f "$MODEL.sha256-ok" ]]; then
  echo "$SHA  $MODEL" | sha256sum -c - && touch "$MODEL.sha256-ok"
fi
mkdir -p "$W/build" "$W/out"
B="$W/build"
# 1. initramfs (live/установщик/установленная система — один и тот же) и ядро со встроенным initramfs
"$BI/build-initramfs.sh" --alpine "$ALP" --out "$B/initramfs.cpio"
"$BI/build-kernel.sh" --src "$KSRC" --out "$B/kernel" --initramfs "$B/initramfs.cpio"
# 2. оверлей initramfs для ISO (метка сборки)
rm -rf "$B/overlay" && mkdir -p "$B/overlay/etc/aios"
echo "iso $VER $(git -C "$REPO" rev-parse --short HEAD)" > "$B/overlay/etc/aios/iso-build"
(cd "$B/overlay" && find . -print0 | cpio --null -o -H newc -R 0:0 --quiet) > "$B/initramfs-aios"
# 3. payload: sysroot Alpine с рабочим столом LXQt 2 + labwc, тема ИИ-ОС, чат, проводник, терминал
"$REPO/scripts/desktop/build-sysroot.sh" --alpine "$ALP" --out "$W/sysroot" --tar "$B/system.tar.zst"
# 4. GRUB (UEFI, standalone): ищет ISO по метке и читает boot/grub/grub.cfg (меню )
cat > "$B/grub-embed.cfg" <<'G'
serial --unit=0 --speed=115200
terminal_input console serial
search --no-floppy --label AIOS_INSTALL --set=root
# шрифт с кириллицей для графического меню (на serial кириллица видна как «?»)
if loadfont (memdisk)/boot/grub/fonts/unicode.pf2; then
  set gfxmode=auto
  insmod gfxterm
  terminal_output gfxterm serial
else
  terminal_output console serial
fi
set prefix=($root)/boot/grub
configfile ($root)/boot/grub/grub.cfg
G
grub-mkstandalone -O x86_64-efi -o "$B/grubx64.efi" \
  --modules="part_gpt part_msdos iso9660 fat search search_label normal linux configfile all_video efi_gop serial terminal echo test font gfxterm" \
  --locales="" --fonts="" "boot/grub/grub.cfg=$B/grub-embed.cfg" \
  "boot/grub/fonts/unicode.pf2=/usr/share/grub/unicode.pf2"
# рабочий стол для live-режима: squashfs из sysroot (AIOS_NO_LIVE_GUI=1 — без него, ISO меньше)
SQ_JSON=""
if [[ -z "${AIOS_NO_LIVE_GUI:-}" ]]; then
  sudo -n mksquashfs "$W/sysroot" "$B/sysroot.sqfs" -comp zstd -Xcompression-level 15 -noappend -no-progress \
    -e proc sys dev run tmp && SQ_JSON=", \"sysroot_sqfs\": \"$B/sysroot.sqfs\""
fi
# модель памяти e5-small (необязательно): WORK/models/embed/multilingual-e5-small-Q8_0.gguf, sha256 сверяется
EMB="$W/models/embed/multilingual-e5-small-Q8_0.gguf"; EMBED_JSON=""
if [[ -f "$EMB" ]]; then
  ESHA=$(PYTHONPATH="$REPO" python3 -c 'from aios import embed_provision as e; print(e.EMBED_SHA256)')
  echo "$ESHA  $EMB" | sha256sum -c - && EMBED_JSON=", \"embed_model\": \"$EMB\""
fi
# 5. ISO (вариант lite: только Qwen3-8B)
cat > "$B/inputs.json" <<J
{"grub_efi": "$B/grubx64.efi", "kernel": "$B/kernel/BOOTX64.EFI", "initramfs": "$B/initramfs-aios",
 "payload_tar": "$B/system.tar.zst", "payload_efi": "$B/kernel/BOOTX64.EFI", "models_dir": "$W/models"$EMBED_JSON$SQ_JSON}
J
rm -rf "$B/isowork"; rm -f "$W/out/aios-$VER-lite-x86_64.iso"
PYTHONPATH="$REPO" python3 -m aios.iso_build run --variant lite --version "$VER" --workdir "$B/isowork" \
  --output-dir "$W/out" --inputs-json "$B/inputs.json" --base-bytes $(( $(stat -c%s "$B/system.tar.zst") + $( [[ -n "$SQ_JSON" ]] && stat -c%s "$B/sysroot.sqfs" || echo 0) + 200*1024*1024 ))
rm -rf "$B/isowork/tree"
(cd "$W/out" && sha256sum "aios-$VER-lite-x86_64.iso" > "aios-$VER-lite-x86_64.iso.sha256" && cat "aios-$VER-lite-x86_64.iso.sha256")
ls -la "$W/out"

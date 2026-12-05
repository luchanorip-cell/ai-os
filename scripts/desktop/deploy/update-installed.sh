#!/bin/sh
# Перевод установленной ИИ-ОС на рабочий стол LXQt 2 + labwc без переустановки.
# Запуск от root на хосте (служебная консоль tty2): sh /mnt/upd/update-installed.sh /mnt/upd
# В каталоге: system-desktop.tar.zst (build-sysroot.sh --tar) или overlay.tar.zst, BOOTX64.EFI (build-kernel.sh), SHA256SUMS.
# Только BOOTX64.EFI без архивов — обновление ядра/initramfs, sysroot не меняется.
# Делает: снапшот @ (откат), новый sysroot рядом со старым с переносом пользователей/настроек,
# замену BOOTX64.EFI на ESP (старый -> BOOTX64-PREV.EFI). Перезагрузку выполняет вызывающий.
# Откат: echo <снапшот> > /aios/etc/rollback-to && reboot (имя снапшота — в журнале ниже);
#        ядро: cp /boot/efi/EFI/BOOT/BOOTX64-PREV.EFI /boot/efi/EFI/BOOT/BOOTX64.EFI
set -eu
U=${1:-/mnt/upd}; S=/aios/sysroot; N=/aios/sysroot.new; TS=$(date +%Y%m%d-%H%M%S)
LOG=/aios/var/log/aios/update-desktop.log
log() { echo "[update] $*"; echo "$(date '+%F %T') $*" >> "$LOG"; }
mountpoint -q /aios || { echo "нет диска данных /aios"; exit 1; }
# ядро в обновлении есть, а ESP не смонтирован — останавливаемся до любых изменений
if [ -f "$U/BOOTX64.EFI" ] && ! mountpoint -q /boot/efi; then echo "ESP /boot/efi не смонтирован — остановка"; exit 1; fi
cd "$U" && sha256sum -c SHA256SUMS
R=$(wget -qO- --header 'Content-Type: application/json' --post-data "{\"reason\":\"${AIOS_SNAP_REASON:-pre-desktop}\"}" http://127.0.0.1:9080/api/snapshot)
log "снапшот: $R"
echo "$R" | grep -q '"ok": true' || { echo "снапшот не создан — остановка"; exit 1; }
if [ ! -f "$U/system-desktop.tar.zst" ] && [ ! -f "$U/overlay.tar.zst" ]; then
  # обновление только ядра/initramfs (BOOTX64.EFI): sysroot рабочего стола не трогаем
  [ -f "$U/BOOTX64.EFI" ] || { echo "нет ни system-desktop.tar.zst, ни overlay.tar.zst, ни BOOTX64.EFI"; exit 1; }
  log "sysroot без изменений (в обновлении только BOOTX64.EFI)"
elif [ ! -f "$U/system-desktop.tar.zst" ] && [ -f "$U/overlay.tar.zst" ]; then
  # малое обновление: только файлы рабочего стола (scripts/desktop/files) поверх sysroot + ядро
  log "накладка overlay.tar.zst на $S"
  zstd -dc "$U/overlay.tar.zst" | tar -x -C "$S" -f -
else
rm -rf "$N"; mkdir -p "$N"
log "распаковка sysroot"
zstd -dc "$U/system-desktop.tar.zst" | tar -x -C "$N" -f -
# данные установщика: пользователи и пароли, имя хоста, часовой пояс, раскладки; домашние каталоги
for f in etc/passwd etc/shadow etc/group etc/gshadow etc/hostname etc/hosts etc/timezone etc/localtime \
         etc/default/keyboard; do
  if [ -e "$S/$f" ] || [ -L "$S/$f" ]; then mkdir -p "$N/${f%/*}"; rm -f "$N/$f"; cp -a "$S/$f" "$N/$f"; fi
done
[ -d "$S/etc/aios" ] && cp -a "$S/etc/aios" "$N/etc/"
for d in home root; do if [ -d "$S/$d" ]; then rm -rf "${N:?}/$d"; cp -a "$S/$d" "$N/$d"; fi; done
# старый sysroot не удаляем (в нём bind-монтирования работающей сессии): переименование, чистка после перезагрузки
# не дать циклу GUI в /init перезапустить старую сессию в новом sysroot до перезагрузки
touch /run/aios/gui-failed
mv "$S" "/aios/sysroot.prev-$TS" && mv "$N" "$S"
log "sysroot заменён, прежний: /aios/sysroot.prev-$TS"
fi
if [ -f "$U/BOOTX64.EFI" ] && mountpoint -q /boot/efi; then
  mount -o remount,rw /boot/efi
  # при любой ошибке ниже вернуть ESP в «только чтение»
  trap 'mount -o remount,ro /boot/efi 2>/dev/null || true' EXIT
  # BOOTX64-PREV.EFI — ядро до первого перехода на рабочий стол (откат к снапшоту pre-desktop), его не трогаем;
  # ядро предыдущего обновления — BOOTX64-LAST.EFI
  if [ -f /boot/efi/EFI/BOOT/BOOTX64-PREV.EFI ]; then P=BOOTX64-LAST.EFI; else P=BOOTX64-PREV.EFI; fi
  cp /boot/efi/EFI/BOOT/BOOTX64.EFI "/boot/efi/EFI/BOOT/$P"
  cp "$U/BOOTX64.EFI" /boot/efi/EFI/BOOT/BOOTX64.EFI.new && mv /boot/efi/EFI/BOOT/BOOTX64.EFI.new /boot/efi/EFI/BOOT/BOOTX64.EFI
  sync; mount -o remount,ro /boot/efi; trap - EXIT
  log "BOOTX64.EFI обновлён (прежний: $P)"
fi
sync
log "готово; нужна перезагрузка"

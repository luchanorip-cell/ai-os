#!/bin/sh
# Исправление владельца файлов в /aios/sysroot после сборки с uid сборщика (1000) — от root на хосте.
# busybox initramfs не умеет find -uid, поэтому find из sysroot через chroot.
chroot /aios/sysroot find / -xdev \( -user 1000 -o -group 1000 \) ! -path /home ! -path "/home/*" ! -path "/tmp/*" \
  -exec chown -h 0:0 {} +
# обёртки старой оболочки, записанные старым gui-session.sh во время перезагрузки
for f in chat files launcher lock notifications screenshot settings terminal; do rm -f /aios/sysroot/usr/local/bin/aios-$f; done
ls -ld /aios/sysroot/etc /aios/sysroot/usr /aios/sysroot/usr/bin /aios/sysroot/usr/local/bin

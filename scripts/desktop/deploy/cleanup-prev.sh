#!/bin/sh
# Удаление прежних sysroot (/aios/sysroot.prev-*) после перезагрузки — только если внутри нет монтирований.
for d in /aios/sysroot.prev-*; do
  [ -d "$d" ] || continue
  if grep -q " $d" /proc/mounts; then echo "пропуск $d: есть монтирования"; continue; fi
  rm -rf "$d" && echo "удалён $d"
done

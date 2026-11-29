#!/bin/sh
# rename-apps.sh SYSROOT LIST — переименование приложений для меню «Пуск» (без правки пакетных файлов)
S="$1"; L="$2"; mkdir -p "$S/usr/local/share/applications"
grep -v '^#' "$L" | while IFS='|' read -r id en ru; do
  src="$S/usr/share/applications/$id.desktop"; [ -f "$src" ] || continue
  awk -v en="$en" -v ru="$ru" '
    /^\[/ { sec=$0 }
    sec=="[Desktop Entry]" && /^Name(\[[^]]*\])?=/ { if (!done) { print "Name=" en; print "Name[ru]=" ru; done=1 }; next }
    sec=="[Desktop Entry]" && /^GenericName(\[[^]]*\])?=/ { next }
    { print }' "$src" > "$S/usr/local/share/applications/$id.desktop"
done

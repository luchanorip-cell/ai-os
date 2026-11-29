#!/bin/sh
# hide-apps.sh SYSROOT LIST — скрыть пункты меню: копия .desktop с NoDisplay=true в /usr/local/share/applications
S="$1"; L="$2"; D="$S/usr/local/share/applications"; mkdir -p "$D"
grep -v '^#' "$L" | while read -r id; do
  [ -n "$id" ] || continue
  src="$D/$id.desktop"; [ -f "$src" ] || src="$S/usr/share/applications/$id.desktop"; [ -f "$src" ] || continue
  awk '/^\[/ { if (sec=="[Desktop Entry]" && !done) { print "NoDisplay=true"; done=1 } sec=$0 }
       sec=="[Desktop Entry]" && /^NoDisplay=/ { next }
       { print }
       END { if (!done) print "NoDisplay=true" }' "$src" > "$D/$id.desktop.new" && mv "$D/$id.desktop.new" "$D/$id.desktop"
done

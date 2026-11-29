#!/bin/sh
# Графическая сессия ИИ-ОС: выполняется ВНУТРИ chroot /aios/sysroot (Alpine).
# Рабочий стол LXQt 2 + labwc (sysroot /usr/lib/aios-desktop); старый вариант labwc + waybar + Qt-чат;
# фолбэк — киоск cage+foot.
# Код выхода != 0 — /init вернёт текстовый чат на tty1.
export PATH=/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin
export XDG_RUNTIME_DIR=/run/aios/xdg HOME=/root LANG=C.UTF-8 LC_ALL=C.UTF-8
export WLR_RENDERER=${WLR_RENDERER:-pixman} WLR_NO_HARDWARE_CURSORS=1 LIBSEAT_BACKEND=seatd
export QT_QPA_PLATFORM=wayland QT_QUICK_BACKEND=software XDG_CURRENT_DESKTOP=labwc:wlroots
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
# Рабочий стол ИИ-ОС (LXQt 2 на labwc) из sysroot: сессия от имени пользователя, тема, чат, панель
[ -x /usr/lib/aios-desktop/session.sh ] && exec /bin/sh /usr/lib/aios-desktop/session.sh
if ! pgrep -x udevd >/dev/null 2>&1; then
  /sbin/udevd --daemon 2>/dev/null || /usr/sbin/udevd --daemon 2>/dev/null
  udevadm trigger --action=add >/dev/null 2>&1; udevadm settle -t 5 >/dev/null 2>&1
fi
if [ -x /usr/bin/labwc ]; then
  python3 /usr/lib/aios-host/aios-desktop-setup.py || echo "aios-desktop-setup: ошибка" >&2
  [ -x /usr/bin/dbus-run-session ] && exec seatd-launch -- dbus-run-session labwc
  exec seatd-launch -- labwc
fi
[ -f /etc/aios-foot.ini ] || cp /usr/lib/aios-host/foot.ini /etc/aios-foot.ini
exec seatd-launch -- cage -s -- foot -c /etc/aios-foot.ini -T "ИИ-ОС" /usr/bin/python3 /usr/lib/aios-host/aios-chat.py

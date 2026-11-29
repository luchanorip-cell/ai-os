#!/bin/sh
# Сессия рабочего стола ИИ-ОС (LXQt 2 + labwc, Wayland). Выполняется от root ВНУТРИ chroot /aios/sysroot;
# вызывается из gui-session.sh образа. Сессия запускается от имени пользователя, созданного установщиком.
export PATH=/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin
# /dev/shm нужен Wayland (keymap, буферы wl_shm): в initramfs /dev — devtmpfs без shm
mountpoint -q /dev/shm || { mkdir -p /dev/shm; mount -t tmpfs -o mode=1777,nosuid,nodev shm /dev/shm; }
U="${AIOS_SESSION_USER:-$(awk -F: '$3>=1000 && $3<60000 {print $1; exit}' /etc/passwd)}"
[ -n "$U" ] || U=root
UIDN=$(awk -F: -v u="$U" '$1==u {print $3}' /etc/passwd); GIDN=$(awk -F: -v u="$U" '$1==u {print $4}' /etc/passwd)
UHOME=$(awk -F: -v u="$U" '$1==u {print $6}' /etc/passwd); [ -n "$UHOME" ] || UHOME=/root
RT=/run/user/$UIDN
mkdir -p "$RT" /run/aios && chown "$UIDN:$GIDN" "$RT" && chmod 700 "$RT"
[ -d "$UHOME" ] || { mkdir -p "$UHOME"; chown "$UIDN:$GIDN" "$UHOME"; }
LANG_UI=$(python3 -c 'import yaml;print(((yaml.safe_load(open("/aios-etc/aios.yaml")) or {}).get("ui") or {}).get("lang","ru"))' 2>/dev/null || echo ru)
case "$LANG_UI" in en*) L=en_US.UTF-8;; *) L=ru_RU.UTF-8;; esac
if [ -z "$AIOS_PREVIEW" ] && ! pgrep -x udevd >/dev/null 2>&1; then
  /sbin/udevd --daemon 2>/dev/null || /usr/sbin/udevd --daemon 2>/dev/null
  udevadm trigger --action=add >/dev/null 2>&1; udevadm settle -t 5 >/dev/null 2>&1
fi
# отметки старта сеанса для /perf (имя uptime); файл в /run/aios, пишут и программы сеанса
EV=/run/aios/session-events; touch $EV && chmod 666 $EV
echo "session-sh $(cut -d' ' -f1 /proc/uptime)" >> $EV
python3 /usr/lib/aios-desktop/setup.py --user "$U" --home "$UHOME" --lang "$LANG_UI" || echo "aios setup: ошибка" >&2
# потоки программной отрисовки (llvmpipe) с учётом потоков LLM — считает aiosd
LPN=$(sed -n 's/^LP_NUM_THREADS=\([0-9]*\)$/\1/p' /aios-etc/perf.env 2>/dev/null)
echo "$U:$UHOME" > /run/aios/session-user
ENV="HOME=$UHOME USER=$U LOGNAME=$U XDG_RUNTIME_DIR=$RT LANG=$L LC_ALL=$L LANGUAGE=${L%%_*}
 PATH=/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin
 XDG_CURRENT_DESKTOP=LXQt:labwc:wlroots XDG_SESSION_TYPE=wayland XDG_SESSION_DESKTOP=aios DESKTOP_SESSION=aios XDG_MENU_PREFIX=lxqt-
 QT_QPA_PLATFORM=wayland QT_QPA_PLATFORMTHEME=lxqt QT_QUICK_BACKEND=software QT_WAYLAND_DISABLE_WINDOWDECORATION=1
 GDK_BACKEND=wayland XCURSOR_THEME=Adwaita XCURSOR_SIZE=24 WLR_NO_HARDWARE_CURSORS=1
 WLR_RENDERER=${WLR_RENDERER:-pixman} LIBSEAT_BACKEND=seatd ${WLR_BACKENDS:+WLR_BACKENDS=$WLR_BACKENDS}
 ${WLR_HEADLESS_OUTPUTS:+WLR_HEADLESS_OUTPUTS=$WLR_HEADLESS_OUTPUTS} ${WLR_LIBINPUT_NO_DEVICES:+WLR_LIBINPUT_NO_DEVICES=1}
 ${AIOS_PREVIEW:+AIOS_PREVIEW=1} ${LPN:+LP_NUM_THREADS=$LPN}"
if [ -n "$AIOS_PREVIEW" ]; then
  # предпросмотр на сборочной машине: headless-бэкенд wlroots, без seatd
  exec su -s /bin/sh "$U" -c "cd \"$UHOME\" && exec env -i $(echo $ENV) dbus-run-session labwc"
fi
# seatd: сокет доступен пользователю сессии (DRM/ввод передаются композитору через libseat)
rm -f /run/seatd.sock
seatd -u "$U" -g "$(awk -F: -v g="$GIDN" '$3==g {print $1; exit}' /etc/group)" >/run/aios/seatd.log 2>&1 &
SEATD=$!
for i in 1 2 3 4 5 6 7 8 9 10; do [ -S /run/seatd.sock ] && break; sleep 0.3; done
echo "labwc $(cut -d' ' -f1 /proc/uptime)" >> $EV
su -s /bin/sh "$U" -c "cd \"$UHOME\" && exec env -i $(echo $ENV) dbus-run-session labwc" 
RC=$?
kill $SEATD 2>/dev/null
exit $RC

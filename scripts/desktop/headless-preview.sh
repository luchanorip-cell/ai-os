#!/usr/bin/env bash
# Предпросмотр рабочего стола без ВМ: labwc (headless, pixman) в chroot sysroot + grim.
#   headless-preview.sh --sysroot S start|shot FILE|run 'cmd'|stop [--size 1920x1080]
# Нужен только для итераций дизайна на сборочной машине (без GPU и KVM).
set -euo pipefail
S=""; SIZE=1920x1080; ACT=""; ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in --sysroot) S="$(readlink -f "$2")"; shift 2;; --size) SIZE="$2"; shift 2;;
    start|stop) ACT="$1"; shift;; shot|run) ACT="$1"; ARG="$2"; shift 2;; *) echo "?? $1" >&2; exit 2;; esac
done
[[ -n "$S" && -n "$ACT" ]] || { echo "usage" >&2; exit 2; }
H=/tmp/aios-preview-home
IN() { sudo chroot "$S" /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin HOME=$H \
  XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 LANG=ru_RU.UTF-8 AIOS_PREVIEW=1 "$@"; }
case "$ACT" in
  start)
    for m in dev dev/pts proc sys; do sudo mkdir -p "$S/$m"; mountpoint -q "$S/$m" || sudo mount --bind "/$m" "$S/$m"; done
    mountpoint -q "$S/dev/shm" || sudo mount -t tmpfs -o mode=1777 tmpfs "$S/dev/shm"
    sudo mkdir -p "$S/run/aios-preview" "$S/run/aios" "$S/tmp" && sudo chmod 700 "$S/run/aios-preview" && sudo chmod 1777 "$S/tmp"
    echo RU | sudo tee "$S/run/aios/layout" >/dev/null
    sudo chroot "$S" /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin HOME=$H \
      XDG_RUNTIME_DIR=/run/aios-preview WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_HEADLESS_OUTPUTS=1 \
      WLR_LIBINPUT_NO_DEVICES=1 LANG=ru_RU.UTF-8 AIOS_PREVIEW=1 AIOS_SIZE=$SIZE \
      /bin/sh /usr/lib/aios-desktop/session.sh > /tmp/aios-preview.log 2>&1 &
    sleep 6; IN wlr-randr --output HEADLESS-1 --custom-mode "$SIZE" || true; sleep 3; echo started;;
  shot) IN grim /tmp/preview-shot.png && sudo cp "$S/tmp/preview-shot.png" "$ARG" && sudo chown "$(id -u)" "$ARG" && echo "$ARG";;
  run) IN /bin/sh -c "$ARG";;
  stop) sudo pkill -f 'labwc' || true; sleep 1; for m in dev/shm dev/pts dev proc sys; do sudo umount -l "$S/$m" 2>/dev/null || true; done;;
esac

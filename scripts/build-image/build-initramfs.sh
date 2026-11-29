#!/usr/bin/env bash
# Сборка initramfs ИИ-ОС (итерация 2) на Alpine (musl): busybox, python3 + PyYAML, btrfs-progs, curl,
# git + openssh-client, apk-tools, kbd + шрифт Terminus, efibootmgr, dosfstools, llama-server,
# пакет aios/, /init, aiosd, чаты. Модели и GUI-стек сюда НЕ входят (они на диске данных).
# Использование: build-initramfs.sh --alpine DIR --out FILE.cpio [--repo DIR] (нужен sudo)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
ALP=""; OUT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --alpine) ALP="$(readlink -f "$2")"; shift 2;;
    --out) OUT="$(readlink -m "$2")"; shift 2;;
    --repo) REPO="$(readlink -f "$2")"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;;
  esac
done
[[ -x "$ALP/sbin/apk" && -n "$OUT" ]] || { echo "Нужны --alpine (alpine-env.sh) и --out" >&2; exit 2; }
[[ -x "$ALP/opt/llama/bin/llama-server" ]] || { echo "Нет llama-server: запустите build-llama.sh" >&2; exit 2; }
PKGS="busybox busybox-binsh musl alpine-baselayout-data alpine-keys apk-tools python3 py3-yaml btrfs-progs
 curl ca-certificates git openssh-client-default kbd font-terminus libstdc++ libgcc efibootmgr dosfstools e2fsprogs-extra
 wipefs lsblk sgdisk parted partx zstd tar"
ST="$ALP/stage-initramfs"
sudo rm -rf "$ST" && sudo mkdir -p "$ST"
sudo chroot "$ALP" /sbin/apk --root /stage-initramfs --initdb --keys-dir /etc/apk/keys \
  --repositories-file /etc/apk/repositories --no-cache add -q $PKGS 2>&1 | grep -v -e "exited with error 127" -e unshare || true
# триггеры (busybox-ссылки, сертификаты) — вручную: в chroot сборщика нет unshare
sudo chroot "$ST" /bin/busybox --install -s
sudo chroot "$ST" /usr/sbin/update-ca-certificates >/dev/null 2>&1 || true
# обрезка: тесты/idle/tk python, документация, кэши
sudo rm -rf "$ST"/usr/lib/python3*/test "$ST"/usr/lib/python3*/idlelib "$ST"/usr/lib/python3*/tkinter \
  "$ST"/usr/lib/python3*/ensurepip "$ST"/usr/share/man "$ST"/usr/share/doc "$ST"/var/cache/apk/* \
  "$ST"/usr/share/git-core/templates "$ST"/usr/share/consolefonts/[!t]* 2>/dev/null || true
sudo find "$ST/usr/lib" -name __pycache__ -prune -exec rm -rf {} +
# встроенный движок (plan_install_into_initramfs)
sudo install -m755 "$ALP/opt/llama/bin/llama-server" "$ST/usr/bin/llama-server"
sudo install -m755 "$ALP/opt/llama/bin/llama-bench" "$ST/usr/bin/llama-bench"
# корень ИИ-ОС
sudo cp -a "$HERE/rootfs/." "$ST/"
sudo mkdir -p "$ST/usr/lib/aios/modules" "$ST/usr/share/udhcpc"
sudo cp -a "$REPO/aios" "$ST/usr/lib/aios/modules/"
sudo find "$ST/usr/lib/aios" -name __pycache__ -prune -exec rm -rf {} +
sudo cp "$ST/usr/share/consolefonts/ter-v16n.psf.gz" "$ST/usr/share/consolefonts/aios.psf.gz"
git -C "$REPO" rev-parse --short HEAD | sudo tee "$ST/etc/aios/build-commit" >/dev/null
cat "$ALP/opt/llama/VERSION" | sudo tee "$ST/etc/aios/llama-version" >/dev/null
date -u +%FT%TZ | sudo tee "$ST/etc/aios/build-date" >/dev/null
echo aios | sudo tee "$ST/etc/hostname" >/dev/null
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/rootfs/usr/lib/aios/aiosd.py")
printf 'NAME="ИИ-ОС"\nID=aios\nVERSION_ID=%s\nPRETTY_NAME="ИИ-ОС %s"\nHOME_URL="https://github.com/luchanorip-cell/ai-os"\n' "$VER" "$VER" | sudo tee "$ST/etc/os-release" "$ST/usr/lib/os-release" >/dev/null
printf '127.0.0.1 localhost aios\n' | sudo tee "$ST/etc/hosts" >/dev/null
sudo mkdir -p "$ST/etc/profile.d"; printf 'export PS1="aios# "\nexport PATH=/usr/sbin:/usr/bin:/sbin:/bin\n' | sudo tee "$ST/etc/profile.d/aios.sh" >/dev/null
sudo mkdir -p "$ST/dev" "$ST/proc" "$ST/sys" "$ST/run" "$ST/tmp" "$ST/root"; sudo rm -f "$ST/dev/console" "$ST/dev/null"
sudo mknod -m 600 "$ST/dev/console" c 5 1
sudo mknod -m 666 "$ST/dev/null" c 1 3
sudo chmod 755 "$ST/init"
(cd "$ST" && sudo find . -print0 | sudo cpio --null -o -H newc -R 0:0 --quiet) > "$OUT"
echo "initramfs: $OUT  $(du -h "$OUT" | cut -f1) (несжатый cpio; ядро сожмёт zstd)"

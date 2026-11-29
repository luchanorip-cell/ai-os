#!/usr/bin/env bash
# Сборочное окружение Alpine (musl) для образа ИИ-ОС: chroot из alpine-minirootfs.
# Использование: alpine-env.sh --dir DIR [--version 3.24.4] (нужен sudo)
# Внутри: build-base, cmake, ninja, linux-headers, git — для сборки llama.cpp под musl.
set -euo pipefail
DIR=""; VER="3.24.4"
while [[ $# -gt 0 ]]; do
  case "$1" in --dir) DIR="$(readlink -m "$2")"; shift 2;; --version) VER="$2"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -n "$DIR" ]] || { echo "Нужен --dir" >&2; exit 2; }
BR="v${VER%.*}"
if [[ ! -x "$DIR/sbin/apk" ]]; then
  tmp=$(mktemp -d)
  curl -fsSL -o "$tmp/mini.tgz" "https://dl-cdn.alpinelinux.org/alpine/$BR/releases/x86_64/alpine-minirootfs-$VER-x86_64.tar.gz"
  sudo mkdir -p "$DIR" && sudo tar xzf "$tmp/mini.tgz" -C "$DIR" && rm -rf "$tmp"
fi
sudo cp /etc/resolv.conf "$DIR/etc/"
for m in proc dev sys; do mountpoint -q "$DIR/$m" || sudo mount --rbind "/$m" "$DIR/$m"; done
sudo chroot "$DIR" /sbin/apk add -q build-base cmake ninja linux-headers git
echo "Alpine $VER: $DIR"

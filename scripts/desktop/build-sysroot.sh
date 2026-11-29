#!/usr/bin/env bash
# Сборка sysroot ИИ-ОС с рабочим столом (LXQt 2 на labwc, Wayland) в каталог S.
#   build-sysroot.sh --alpine /var/aios-build/alpine --out /var/aios-iso/sysroot [--tar FILE]
# Пакеты: scripts/desktop/packages.txt. Тема/обои/иконки ИИ-ОС: scripts/desktop/files (копируются поверх).
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
HERE="$(cd "$(dirname "$0")" && pwd)"
ALP=""; S=""; TAR=""
while [[ $# -gt 0 ]]; do
  case "$1" in --alpine) ALP="$(readlink -f "$2")"; shift 2;; --out) S="$(readlink -m "$2")"; shift 2;;
    --tar) TAR="$(readlink -m "$2")"; shift 2;; *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -n "$ALP" && -n "$S" ]] || { echo "Нужны --alpine и --out" >&2; exit 2; }
PKGS="$(grep -v '^#' "$HERE/packages.txt" | tr '\n' ' ')"
sudo mkdir -p "$S" "$ALP/mnt/sysroot"
while mountpoint -q "$ALP/mnt/sysroot"; do sudo umount "$ALP/mnt/sysroot"; done  # старый bind мог указывать на удалённый каталог
sudo mount --bind "$S" "$ALP/mnt/sysroot"
sudo chroot "$ALP" sh -c "apk --root /mnt/sysroot --keys-dir /etc/apk/keys --repositories-file /etc/apk/repositories \
  --initdb --no-scripts add -q $PKGS"
sudo umount "$ALP/mnt/sysroot" || true
sudo chroot "$S" /bin/busybox --install -s
# кэши, которые обычно строят post-install скрипты (--no-scripts)
sudo chroot "$S" sh -c 'fc-cache -f >/dev/null 2>&1; gdk-pixbuf-query-loaders --update-cache >/dev/null 2>&1;
  for d in /usr/share/icons/*/; do gtk-update-icon-cache -q -f "$d" 2>/dev/null; done;
  update-mime-database /usr/share/mime >/dev/null 2>&1; glib-compile-schemas /usr/share/glib-2.0/schemas 2>/dev/null; true'
# облегчение: статические библиотеки, заголовки, документация, лишние переводы
sudo find "$S" -name '*.a' -delete
sudo rm -rf "$S/usr/include" "$S/var/cache/apk/"* "$S/usr/share/doc" "$S/usr/share/man" "$S/usr/share/gtk-doc"
sudo find "$S/usr/share/locale" -mindepth 1 -maxdepth 1 -type d ! -name 'ru*' ! -name 'en*' -exec rm -rf {} + 2>/dev/null || true
sudo find "$S/usr/share" -path '*/translations/*' -name '*.qm' ! -name '*_ru*' ! -name '*_en*' -delete 2>/dev/null || true
# зависимости, не нужные рабочему столу (QtWebEngine, LLVM 21 для shiboken6, варианты Papirus): prune.txt
grep -v '^#' "$HERE/prune.txt" | while read -r pat; do [ -n "$pat" ] && sudo sh -c "rm -rf $S/$pat"; done
sudo cp "$ALP/etc/apk/repositories" "$S/etc/apk/repositories"
# файлы ИИ-ОС: тема, обои, иконки, .desktop, конфиги по умолчанию
sudo cp -a --no-preserve=ownership "$HERE/files/." "$S/"
sudo find "$S/usr/lib/aios-desktop" -name __pycache__ -prune -exec rm -rf {} +   # кэш байткода со сборочной машины не нужен
# тема иконок AIOS: папки Papirus в цветах ИИ-ОС
sudo python3 "$HERE/tools/make-icon-theme.py" "$S"
sudo "$HERE/tools/rename-apps.sh" "$S" "$HERE/rename-apps.txt"
sudo "$HERE/tools/hide-apps.sh" "$S" "$HERE/hide-apps.txt"
# всё в sysroot принадлежит root (файлы из репозитория не должны получить uid сборщика)
sudo find "$S" -xdev \( -uid "$(id -u)" -o -gid "$(id -g)" \) -exec chown -h 0:0 {} +
sudo du -sh "$S"
if [[ -n "$TAR" ]]; then
  sudo tar -C "$S" --exclude=./dev/* --exclude=./proc/* --exclude=./sys/* --exclude=./mnt/* --exclude=./run/* \
    --exclude=./aios-etc/* --exclude=./usr/lib/aios-host/* --exclude=./models/* -I 'zstd -T0 -12' -cpf "$TAR" .
  sudo chown "$(id -u):$(id -g)" "$TAR"; ls -la "$TAR"
fi

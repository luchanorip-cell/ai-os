#!/usr/bin/env bash
# Скачать исходники ядра Linux с kernel.org. В git архив не кладётся.
#
# Рекомендуемая линейка по умолчанию — последнее longterm 6.18
# (на 2026-11-28: 6.18.65, projected EOL декабрь 2028, источник: https://www.kernel.org/
# и https://www.kernel.org/releases.html). Актуальный патч-релиз скрипт уточняет
# по https://www.kernel.org/finger_banner, если доступен.
set -euo pipefail

SERIES="${AIOS_KERNEL_SERIES:-6.18}"
DEST="${AIOS_KERNEL_DIR:-/var/lib/aios/kernel}"
DRY_RUN=0
VERSION=""

usage() {
  cat <<'EOF'
Использование: download-kernel.sh [--dest DIR] [--series X.Y] [--version X.Y.Z] [--dry-run]

  --dest DIR        куда положить tar.xz (по умолчанию /var/lib/aios/kernel)
  --series X.Y      линейка longterm (по умолчанию 6.18)
  --version X.Y.Z   точная версия; если не указана — берётся из finger_banner
                    kernel.org для этой линейки
  --dry-run         не скачивать, только показать URL

Источники:
  https://www.kernel.org/finger_banner
  https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-VERSION.tar.xz
  подпись: linux-VERSION.tar.sign (для .xz сначала разжимают, затем проверяют)

На 2026-11-28 kernel.org сообщал такие longterm: 6.18.65, 6.12.119, 6.6.163,
6.1.193, 5.15.226, 5.10.275. Актуальные 5.15 и 5.10 имеют projected EOL
декабрь 2026 — для нового проекта их лучше не брать.
EOF
}

resolve_version() {
  local series="$1"
  local banner
  if ! banner=$(curl -fsSL --max-time 20 https://www.kernel.org/finger_banner); then
    echo "Не удалось получить https://www.kernel.org/finger_banner" >&2
    return 1
  fi
  local ver
  ver=$(printf '%s\n' "$banner" | sed -n "s/.*latest longterm ${series} version of the Linux kernel is: //p" | awk '{print $1}')
  if [[ -z "$ver" ]]; then
    echo "В finger_banner нет longterm-линейки $series. Укажите --version." >&2
    echo "$banner" >&2
    return 1
  fi
  echo "$ver"
}

major_dir() {
  local ver="$1"
  local major="${ver%%.*}"
  echo "v${major}.x"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --series) SERIES="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Неизвестный аргумент: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]] && ! command -v curl >/dev/null 2>&1; then
    VERSION="${SERIES}.x-unknown"
    echo "DRY-RUN: curl недоступен, точная версия не разрешена. Укажите --version." >&2
  else
    command -v curl >/dev/null 2>&1 || { echo "Нужен curl." >&2; exit 1; }
    VERSION=$(resolve_version "$SERIES")
  fi
fi

base="https://cdn.kernel.org/pub/linux/kernel/$(major_dir "$VERSION")"
tarball="linux-${VERSION}.tar.xz"
sign="linux-${VERSION}.tar.sign"
url_tar="${base}/${tarball}"
url_sig="${base}/${sign}"

echo "Версия:     $VERSION"
echo "Назначение: $DEST"
echo "Архив:      $url_tar"
echo "Подпись:    $url_sig"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY-RUN: скачивание пропущено."
  exit 0
fi

command -v curl >/dev/null 2>&1 || { echo "Нужен curl." >&2; exit 1; }
mkdir -p "$DEST"
curl -L --fail --retry 3 --continue-at - -o "$DEST/$tarball" "$url_tar"
curl -L --fail --retry 3 -o "$DEST/$sign" "$url_sig"
echo "Скачано в $DEST. Проверьте подпись (gpg) после unxz архива, как советует kernel.org."

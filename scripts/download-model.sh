#!/usr/bin/env bash
# Скачать официальный GGUF Qwen3-Next-80B-A3B-Instruct.
# Веса в git не кладутся — только в каталог назначения (по умолчанию /var/lib/aios/models).
#
# Источник размеров и имён файлов (проверено 2026-11-28):
#   https://huggingface.co/api/models/Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF?blobs=true
#   репозиторий: https://huggingface.co/Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF
set -euo pipefail

REPO="${AIOS_HF_REPO:-Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF}"
DEST="${AIOS_MODELS_DIR:-/var/lib/aios/models}"
QUANT="Q4_K_M"
DRY_RUN=0

usage() {
  cat <<'EOF'
Использование: download-model.sh [--dest DIR] [--quant QUANT] [--dry-run] [--list]

  --dest DIR     каталог для GGUF (по умолчанию /var/lib/aios/models
                 или переменная AIOS_MODELS_DIR)
  --quant QUANT  один из официальных квантов: Q4_K_M (по умолчанию),
                 Q5_0, Q5_K_M, Q6_K, Q8_0, F16
  --list         показать официальные кванты и точные размеры в байтах
  --dry-run      не скачивать, только показать URL и размер

F16 в официальном репозитории лежит четырьмя шардами
Qwen3-Next-80B-A3B-Instruct-0000N-of-00004.gguf.

Неофициальные более мелкие кванты (Unsloth и др.) этим скриптом
не скачиваются: их размеры и качество нужно проверять отдельно.
EOF
}

# Имя файла и размер в байтах — из Hugging Face API на 2026-11-28.
file_for_quant() {
  case "$1" in
    Q4_K_M) echo "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" ;;
    Q5_0)   echo "Qwen3-Next-80B-A3B-Instruct-Q5_0.gguf" ;;
    Q5_K_M) echo "Qwen3-Next-80B-A3B-Instruct-Q5_K_M.gguf" ;;
    Q6_K)   echo "Qwen3-Next-80B-A3B-Instruct-Q6_K.gguf" ;;
    Q8_0)   echo "Qwen3-Next-80B-A3B-Instruct-Q8_0.gguf" ;;
    F16)    echo "SHARD" ;;
    *)      return 1 ;;
  esac
}

size_for_quant() {
  case "$1" in
    Q4_K_M) echo 48410988384 ;;
    Q5_0)   echo 54994915168 ;;
    Q5_K_M) echo 56710369120 ;;
    Q6_K)   echo 65528461152 ;;
    Q8_0)   echo 84812052320 ;;
    F16)    echo 159458212512 ;;
    *)      return 1 ;;
  esac
}

list_quants() {
  cat <<'EOF'
Официальные GGUF Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF
(байты — из Hugging Face API, проверено 2026-11-28):

  QUANT    BYTES         FILE
  Q4_K_M   48410988384   Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf
  Q5_0     54994915168   Qwen3-Next-80B-A3B-Instruct-Q5_0.gguf
  Q5_K_M   56710369120   Qwen3-Next-80B-A3B-Instruct-Q5_K_M.gguf
  Q6_K     65528461152   Qwen3-Next-80B-A3B-Instruct-Q6_K.gguf
  Q8_0     84812052320   Qwen3-Next-80B-A3B-Instruct-Q8_0.gguf
  F16      159458212512  4 шарда Qwen3-Next-80B-A3B-Instruct-0000N-of-00004.gguf
                         (49124906336 + 49283091648 + 49018006816 + 12032207712)

На карточке Hugging Face те же файлы показаны как 48.4 / 55 / 56.7 / 65.5 / 84.8 GB
(десятичные гигабайты, 1 GB = 10^9 байт).
EOF
}

F16_SHARDS=(
  "Qwen3-Next-80B-A3B-Instruct-00001-of-00004.gguf:49124906336"
  "Qwen3-Next-80B-A3B-Instruct-00002-of-00004.gguf:49283091648"
  "Qwen3-Next-80B-A3B-Instruct-00003-of-00004.gguf:49018006816"
  "Qwen3-Next-80B-A3B-Instruct-00004-of-00004.gguf:12032207712"
)

hf_url() {
  local file="$1"
  echo "https://huggingface.co/${REPO}/resolve/main/${file}"
}

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "Нужна команда $1 (curl или huggingface-cli)." >&2
    exit 1
  }
}

download_file() {
  local url="$1" out="$2" size="$3"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "DRY-RUN  $size  $url"
    echo "         -> $out"
    return 0
  fi
  mkdir -p "$(dirname "$out")"
  if command -v huggingface-cli >/dev/null 2>&1; then
    huggingface-cli download "$REPO" "$(basename "$out")" --local-dir "$(dirname "$out")"
  else
    need_cmd curl
    curl -L --fail --retry 3 --continue-at - -o "$out" "$url"
  fi
  if [[ -f "$out" ]]; then
    local got
    got=$(wc -c < "$out" | tr -d ' ')
    if [[ "$got" != "$size" ]]; then
      echo "Предупреждение: размер $out = $got байт, ожидалось $size." >&2
    fi
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --quant) QUANT="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --list) list_quants; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Неизвестный аргумент: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if ! size_for_quant "$QUANT" >/dev/null; then
  echo "Неизвестный квант: $QUANT (см. --list)" >&2
  exit 2
fi

echo "Репозиторий: $REPO"
echo "Квант:       $QUANT"
echo "Назначение:  $DEST"
echo "Размер:      $(size_for_quant "$QUANT") байт"

if [[ "$QUANT" == "F16" ]]; then
  for entry in "${F16_SHARDS[@]}"; do
    file="${entry%%:*}"
    size="${entry##*:}"
    download_file "$(hf_url "$file")" "$DEST/$file" "$size"
  done
else
  file=$(file_for_quant "$QUANT")
  size=$(size_for_quant "$QUANT")
  download_file "$(hf_url "$file")" "$DEST/$file" "$size"
fi

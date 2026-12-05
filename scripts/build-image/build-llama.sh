#!/usr/bin/env bash
# Сборка llama.cpp llama-server под musl (Alpine chroot) для встроенного движка ИИ-ОС.
# CPU-only, AVX2/FMA/F16C (Haswell+; i7-7700K), без AVX-512, без CUDA/Vulkan/Metal, статические libllama/ggml.
# llama.cpp закреплён на коммите LLAMA_REF; поверх накладываются патчи patches/llama.cpp/*.patch
# (CG-NSREP v5: подкачка MoE-экспертов, флаги --expert-prefetch/--expert-paging-mib).
# Использование: build-llama.sh --alpine DIR [--ref SHA] [--patches DIR] [--jobs N] [--force]
# Результат: DIR/opt/llama/bin/{llama-server,llama-bench}, DIR/opt/llama/VERSION ("115deee+cg-nsrep-v5"),
#            DIR/opt/llama/BUILD-ID (коммит + sha256 патчей: при изменении пересборка).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
LLAMA_REF="115deee8ecfbbacb1ab8a6137b62aac1f2f0724d"
ALP=""; REF="$LLAMA_REF"; PATCHES="$REPO/patches/llama.cpp"; JOBS="$(nproc)"; FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in --alpine) ALP="$(readlink -f "$2")"; shift 2;; --ref) REF="$2"; shift 2;;
    --patches) PATCHES="$(readlink -f "$2")"; shift 2;; --jobs) JOBS="$2"; shift 2;; --force) FORCE=1; shift;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -x "$ALP/sbin/apk" ]] || { echo "Сначала alpine-env.sh --dir $ALP" >&2; exit 2; }
shopt -s nullglob; PATCH_FILES=("$PATCHES"/*.patch); shopt -u nullglob
PHASH="none"; [[ ${#PATCH_FILES[@]} -gt 0 ]] && PHASH="$(cat "${PATCH_FILES[@]}" | sha256sum | cut -c1-16)"
BUILD_ID="$REF patches:$PHASH"
if [[ $FORCE == 0 && -x "$ALP/opt/llama/bin/llama-server" && "$(cat "$ALP/opt/llama/BUILD-ID" 2>/dev/null)" == "$BUILD_ID" ]]; then
  echo "llama.cpp уже собран ($BUILD_ID): $(cat "$ALP/opt/llama/VERSION")"; exit 0
fi
SRC=/src/llama.cpp
sudo mkdir -p "$ALP$SRC"
G=(sudo git -C "$ALP$SRC" -c advice.detachedHead=false)
[[ -d "$ALP$SRC/.git" ]] || "${G[@]}" init -q
"${G[@]}" remote get-url origin >/dev/null 2>&1 || "${G[@]}" remote add origin https://github.com/ggml-org/llama.cpp
# закреплённый коммит (полный SHA можно забрать с GitHub без всей истории)
"${G[@]}" cat-file -e "$REF^{commit}" 2>/dev/null || "${G[@]}" fetch -q --depth 1 origin "$REF"
"${G[@]}" checkout -q -f "$REF"
"${G[@]}" clean -q -fdx -e build
for p in "${PATCH_FILES[@]}"; do
  echo "Патч: $(basename "$p")"
  sudo git -C "$ALP$SRC" apply --check "$p" && sudo git -C "$ALP$SRC" apply "$p"
done
SHORT="$("${G[@]}" rev-parse --short=7 HEAD)"; VER="$SHORT"
for p in "${PATCH_FILES[@]}"; do n="$(basename "$p" .patch)"; n="${n#[0-9][0-9][0-9][0-9]-}"; VER="$VER+${n%%-expert*}"; done
sudo chroot "$ALP" /bin/sh -c "cd $SRC && cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON \
  -DGGML_BMI2=ON -DGGML_AVX512=OFF -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DGGML_METAL=OFF -DGGML_OPENMP=OFF \
  -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF && \
  cmake --build build -j$JOBS --target llama-server llama-bench && \
  mkdir -p /opt/llama/bin && install -m755 build/bin/llama-server build/bin/llama-bench /opt/llama/bin/ && \
  strip /opt/llama/bin/*"
echo "$VER" | sudo tee "$ALP/opt/llama/VERSION" >/dev/null
echo "$BUILD_ID" | sudo tee "$ALP/opt/llama/BUILD-ID" >/dev/null
if [[ ${#PATCH_FILES[@]} -gt 0 ]]; then
  # патч CG-NSREP должен добавить флаги подкачки экспертов
  sudo chroot "$ALP" /opt/llama/bin/llama-server --help 2>&1 | grep -q -- "--expert-paging-mib" \
    || { echo "llama-server собран без флагов --expert-paging-mib (патч не применился?)" >&2; exit 1; }
fi
echo "llama.cpp $VER: $(du -h "$ALP/opt/llama/bin/llama-server" | cut -f1) $ALP/opt/llama/bin/llama-server"

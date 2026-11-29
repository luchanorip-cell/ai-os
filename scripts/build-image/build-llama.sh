#!/usr/bin/env bash
# Сборка llama.cpp llama-server под musl (Alpine chroot) для встроенного движка ИИ-ОС.
# CPU-only, AVX2/FMA/F16C (Haswell+; i7-7700K), без AVX-512, без CUDA/Vulkan/Metal, статические libllama/ggml.
# Использование: build-llama.sh --alpine DIR [--ref master] [--jobs N]
# Результат: DIR/opt/llama/bin/{llama-server,llama-bench}
set -euo pipefail
ALP=""; REF="master"; JOBS="$(nproc)"
while [[ $# -gt 0 ]]; do
  case "$1" in --alpine) ALP="$(readlink -f "$2")"; shift 2;; --ref) REF="$2"; shift 2;; --jobs) JOBS="$2"; shift 2;;
    *) echo "Неизвестный аргумент: $1" >&2; exit 2;; esac
done
[[ -x "$ALP/sbin/apk" ]] || { echo "Сначала alpine-env.sh --dir $ALP" >&2; exit 2; }
SRC=/src/llama.cpp
if [[ ! -d "$ALP$SRC/.git" ]]; then
  sudo mkdir -p "$ALP/src"
  sudo git clone -q --depth 1 --branch "$REF" https://github.com/ggml-org/llama.cpp "$ALP$SRC"
fi
sudo chroot "$ALP" /bin/sh -c "cd $SRC && cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON \
  -DGGML_BMI2=ON -DGGML_AVX512=OFF -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DGGML_METAL=OFF -DGGML_OPENMP=OFF \
  -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF && \
  cmake --build build -j$JOBS --target llama-server llama-bench && \
  mkdir -p /opt/llama/bin && install -m755 build/bin/llama-server build/bin/llama-bench /opt/llama/bin/ && \
  strip /opt/llama/bin/* && git rev-parse --short HEAD > /opt/llama/VERSION"
echo "llama.cpp $(cat "$ALP/opt/llama/VERSION"): $(du -h "$ALP/opt/llama/bin/llama-server" | cut -f1) $ALP/opt/llama/bin/llama-server"

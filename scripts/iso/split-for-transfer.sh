#!/bin/bash
# Делит ISO на head (до модели) + tail; модель скачивается на ПК с HF отдельно.
# Нужен, когда ISO (5.6 ГБ) надо перенести на ПК через канал с лимитом ~100 МиБ на файл: на ПК модель
# скачивается с Hugging Face, затем head.part.* + gguf + iso-tail.bin склеиваются, sha256 совпадает с ISO.
set -e
cd /var/aios-iso; ISO=out/aios-0.3.0-lite-x86_64.iso
LBA=$(xorriso -indev $ISO -find /models -type f -exec report_lba 2>/dev/null | awk -F, '/File data lba:  0/{gsub(/ /,"",$2); print $2}')
OFF=$((LBA*2048)); MS=5027783488; SZ=$(stat -c%s $ISO)
cmp -n $MS <(tail -c +$((OFF+1)) $ISO) models/Qwen3-8B-Q4_K_M.gguf
rm -rf xfer; mkdir xfer
head -c $OFF $ISO | split -b 50000000 -d -a 2 - xfer/head.part.
tail -c $((SZ-OFF-MS)) $ISO > xfer/iso-tail.bin
cat xfer/head.part.* models/Qwen3-8B-Q4_K_M.gguf xfer/iso-tail.bin | sha256sum
cd xfer && sha256sum head.part.* iso-tail.bin > parts.sha256 && ls

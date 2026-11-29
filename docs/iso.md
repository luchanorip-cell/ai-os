# Сборка ISO

Один UEFI-ISO: live-режим, установщик и та же система после установки.
Встроенная модель — Qwen3-8B Q4_K_M. **Qwen3-Next-80B-A3B в ISO нет**: она скачивается из интернета
(установщик предложит её сам, если железо тянет; позже — `/model install next` или «Модель…» в Qt-чате).

## Сборка

```sh
scripts/build-image/alpine-env.sh --dir /var/aios-build/alpine          # chroot Alpine для сборки (sudo)
scripts/download-kernel.sh --series 6.18 --dest /var/aios-build/src     # исходники ядра
scripts/iso/make-iso.sh --work /var/aios-iso --alpine /var/aios-build/alpine \
    --kernel-src /var/aios-build/src/linux-6.18.65 --version 0.4.0
# -> /var/aios-iso/out/aios-0.4.0-lite-x86_64.iso (+ .sha256)
```

Шаги: проверка sha256 модели → initramfs (Alpine/musl, aiosd, установщик) → ядро 6.18 c встроенным initramfs
(EFI stub) → sysroot GUI (labwc, waybar, foot, PySide6, pcmanfm-qt, fuzzel, mako, grim) → `system.tar.zst`
→ GRUB standalone (шрифт с кириллицей в memdisk) → раскладка ISO (`python3 -m aios.iso_build run`).

Меню GRUB: «Установить ИИ-ОС» (по умолчанию, 5 с), «Установить в текстовом режиме», «Запустить без установки».
Параметр ядра `aios.mode=install|install-text|live`.

## Установка

* Интерактивно: меню на tty1 (язык ru/en, раскладки и хоткей, часовой пояс, сеть, диск, пользователь,
  фраза подтверждения стирания).
* Без вопросов: диск vfat с меткой `AIOSAUTO` и файлом `answers.json` (см. `scripts/iso/vm-test.py`,
  поле `password_hash` — SHA-512 crypt, пароль открытым текстом в файле не нужен).
* Разметка: ESP 512 МиБ (`AIOS-ESP`) + btrfs `aios-data` с подтомами `@`, `@snapshots`, `@models`.
  Минимальный диск ≈ 30 ГБ.
* Маркеры для автотестов на ttyS0: `AIOS-MARK installer-started / install-progress N / install-done / reboot`,
  затем `kernel / initramfs / installed-boot / chat-ready`.

## После установки

* tty1: labwc + waybar + Qt-чат (общая лента с веб-чатом, кнопки «Кто ты?», «Модель…», RU/EN);
  tty2: root-оболочка; веб-чат на :9080 (токен печатается на консоль при первом запуске).
* Команды чата: `/who`, `/can`, `/lang ru|en`, `/layout [next|add|remove]`, `/catalog`,
  `/model install next|8b`, `/model cancel`, `/model use next|small`, `/model custom <url> --token-file F`.
* Если встроенный контекст ≤ 6144, модели отдаётся базовый набор из 12 инструментов (полный набор
  занимает ≈ 4K токенов).

## Проверка в QEMU

```sh
scripts/iso/vm-test.py install --iso X.iso --work /var/aios-iso/vmtest [--accel tcg]
scripts/iso/vm-test.py boot --work /var/aios-iso/vmtest [--accel tcg]
```

Скриншоты экрана снимаются через монитор QEMU (`shot-<режим>-NNNNs.png`).

## Память и модель

Если файл модели больше ~60 % RAM, aiosd запускает llama-server с `--no-repack`: CPU-репак весов копирует
модель в анонимную память, и в ВМ на 4–6 ГБ OOM-killer убивал движок (код -9). Без репака веса остаются в mmap.
Qwen3-8B Q4_K_M рассчитана на ≥ 6 ГБ RAM; на 4 ГБ работает только с подкачкой страниц и очень медленно.

## Перенос ISO на ПК

`scripts/iso/split-for-transfer.sh` режет ISO на голову (≈ 580 МБ) и хвост; модель на ПК качается с Hugging Face,
после склейки sha256 совпадает с исходным ISO.

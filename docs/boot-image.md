# Загрузочный образ (EFI) и ВМ Hyper-V

Образ состоит из ядра Linux 6.18 LTS, initramfs на Alpine (musl) и встроенного llama-server. Ubuntu в нём нет. Образ грузится в ВМ Hyper-V Gen2 `aios-boot` и в QEMU+OVMF.

## Как устроен

| Часть | Что внутри |
|---|---|
| `\EFI\BOOT\BOOTX64.EFI` на ESP (FAT32, 512 МиБ, метка AIOS-EFI) | Ядро 6.18.65-aios (EFI stub). initramfs (zstd) и cmdline вшиты, загрузчик не нужен. `CONFIG_FB_HYPERV` выключен, поэтому /dev/dri/card0 отдаётся hyperv_drm (Wayland). |
| `\EFI\AIOS-SB\{shimx64,grubx64,mmx64}.efi`, `\AIOS-DB.cer` | Цепочка для Secure Boot: shim (подписан Microsoft UEFI CA, из Debian shim-signed) → наше ядро, подписанное своим ключом DB, + MokManager. По умолчанию не используется (см. ниже). |
| initramfs, ~92 МБ без сжатия | Alpine 3.24: busybox, python3 + PyYAML, btrfs-progs, curl, git, openssh-client, apk-tools, kbd + Terminus, efibootmgr; `llama-server`/`llama-bench` (llama.cpp 115deee + патч CG-NSREP v5, CPU, AVX2/FMA/F16C, без AVX-512); пакет `aios/`, `/init`, `aiosd`, tty-чат, веб-чат. |
| Раздел 2: btrfs `aios-data` (диск 120 ГиБ, динамический VHDX) | `@` → `/aios` (конфиг, журнал, токен веб-чата, `/aios/sysroot`), `@snapshots`, `@models` → `/models` (chattr +C, вне снапшотов). `/init` создаёт подтома и делает `btrfs filesystem resize max`. |

Порядок загрузки: UEFI → ядро → `/init` (DHCP, btrfs, efivarfs, ESP read-only в /boot/efi) → `aiosd` (с автоперезапуском) → tty1: GUI (cage+foot) или текстовый чат, tty2: оболочка, лог aiosd → ttyS0.

## Встроенная модель и внешний API

- `engine.backend: builtin` (по умолчанию): aiosd запускает `llama-server -m /models/<файл> --host 127.0.0.1 --port 8080 --jinja -np 1`, потоки и контекст подбираются `aios.embedded.tune_engine` + правилом aiosd: если модель меньше половины RAM и RAM ≥ 3.5 ГиБ — ctx 8192, если помещается — 4096. Веса читаются mmap прямо с `/models`. Для MoE-моделей добавляется подкачка экспертов `--expert-prefetch off --expert-paging-mib N` (N до 6144 по RAM), см. [expert-paging.md](expert-paging.md).
- Первая загрузка без моделей: aiosd сам качает маленькую `Qwen3-1.7B-Q4_K_M.gguf` (unsloth, 1.1 ГБ, tool-calling, русский), проверяет sha256, выбирает её и запускает движок. Резерв: `/model install backup` (Qwen3-0.6B-Q8_0).
- `/model install Q4_K_M` — скачать Qwen3-Next-80B-A3B-Instruct Q4_K_M (~48.4 ГБ) в `/models` (curl с докачкой, sha256). `/model use <файл>` — выбрать файл. `/model builtin` — вернуться на встроенный движок.
- `/model http://<хост>:<порт>/v1 [имя]` — переключиться на внешний OpenAI-совместимый API (`engine.backend: openai`, ключ из переменной `AIOS_API_KEY`). Перед каждым переключением делается снапшот.

## Инструменты ИИ

Модель вызывает функции `shell`, `files`, `sysctl`, `service`, `packages` (до 5 шагов на реплику). Перед изменениями делается снапшот (`aios-…-tool-<имя>`), каждое действие пишется в журнал `/aios/var/log/aios/actions.jsonl`. Опасные действия (запись файлов, sysctl, пакеты) ставятся в очередь подтверждения: `/confirm <id>`.

## GUI

При первой загрузке aiosd ставит в `/aios/sysroot` через apk: cage, foot, seatd, eudev, mesa-dri-gallium, font-dejavu, python3 (снапшоты `apk-before`/`apk-after`). Затем `/init` запускает на tty1 `seatd-launch -- cage -s -- foot … aios-chat.py` в chroot (рендерер pixman, Mesa llvmpipe). Если сессия дважды падает быстрее чем за 20 с, tty1 возвращается к текстовому чату. Рабочего стола, файлового менеджера и окон приложений пока нет — это киоск-чат.

## Пакеты, обновления

- `/pkg add <пакеты>` → подтверждение → `apk --root /aios/sysroot add …` со снапшотами до и после.
- Автообновление в режиме `notify`: aiosd проверяет `git ls-remote` репозитория, только если есть ключ `/aios/etc/ssh/deploy_key`. Без ключа статус `no-key` («нет ключа»). Ключ пользователь добавляет сам (read-only deploy key).

## Веб-чат и авторизация

- `http://<IP ВМ>:9080/`. Без токена отвечает 401 (кроме 127.0.0.1). Вход: форма `/login` (cookie `aios_session`) или заголовок `Authorization: Bearer <токен>`.
- Токен генерируется при первой загрузке и печатается один раз на COM1 и в tty-чате (`/token`, `/token hide`). На диске хранится только хеш в `/aios/etc/webchat.token`. Токен не коммитить и не публиковать.
- API: `GET /api/status`, `/api/panel`, `/api/snapshots`, `/api/bootlog`, `/api/enginelog`; `POST /chat {"message": …}` → `{reply, tool_calls, speed{gen_tok_s,prompt_tok_s}}`.

## Secure Boot

`build-all.sh --sign <каталог ключей вне репо>` вызывает `sign-efi.sh`: создаёт ключ DB (RSA-2048, 10 лет), подписывает ядро (`sbsign`, проверка `sbverify`) и кладёт на ESP цепочку shim. Hyper-V не позволяет записать свой PK/db, поэтому единственный путь — шаблон «Microsoft UEFI Certificate Authority» + shim + MOK:
1. В ОС: `efibootmgr -c -d /dev/sda -p 1 -L "AIOS SB" -l '\EFI\AIOS-SB\shimx64.efi'`.
2. `Set-VMFirmware aios-boot -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority`.
3. При первой загрузке shim откроет MokManager → «Enroll key from disk» → `AIOS-DB.cer` → подтвердить → reboot. Этот шаг интерактивный, его нужно сделать в консоли ВМ.

Пока это не сделано, ВМ работает с выключенным Secure Boot и неподписанным `\EFI\BOOT\BOOTX64.EFI`.

## Сборка (Linux, Debian/Ubuntu)

```bash
scripts/build-image/build-all.sh --work /path/aios-img [--sign /path/keys]   # первый раз ~25 мин (llama.cpp), повторно ~6 мин
# результат: /path/aios-img/out/{BOOTX64.EFI, BOOTX64.signed.EFI, aios-boot.vhdx, aios-boot.qcow2, kernel.config, SHA256SUMS}
```

| Скрипт | Что делает |
|---|---|
| `alpine-env.sh` | Alpine chroot для сборки (build-base, cmake). |
| `build-llama.sh` | llama.cpp `115deee` (закреплён) + `patches/llama.cpp/*.patch`, под musl, CPU AVX2 без AVX-512, статический ggml. Пересобирает при смене коммита/патчей. |
| `build-initramfs.sh` | Пакеты Alpine (apk) + llama-server + rootfs + `aios/` → cpio. |
| `build-kernel.sh` | `x86_64_defconfig` + `kernel.fragment` + встроенные initramfs и cmdline. |
| `sign-efi.sh` | Ключ DB, подпись ядра, раскладка shim. Ключи должны лежать вне репозитория. |
| `make-disk.sh` | GPT (ESP 512 МиБ + btrfs, 120 ГиБ) без root → vhdx/qcow2; `--esp-extra` добавляет файлы на ESP. |

Ни ядро, ни образы, ни веса, ни ключи в git не попадают.

Проверка в QEMU: `-m 3072 -smp 4 -device virtio-gpu-pci -nic user,hostfwd=tcp::19080-:9080` (без KVM генерация очень медленная).

## Развёртывание в Hyper-V

```powershell
cd D:\aios\repo
.\new-aios-boot-vm.ps1 -VhdxSource D:\aios\images\v2\aios-boot.vhdx [-Replace] [-Start]   # 4 ГБ, 4 vCPU, SB off
. .\aios-boot-tools.ps1
Get-AiosIp; Save-AiosScreenshot -Path D:\aios\screen.png
```

- Перед заменой диска старый сохраняется как `D:\aios\vm\aios-boot\aios-boot-v1.vhdx`.
- Память: при 3 ГБ модель 1.7B с ctx 8192 упирается в page cache (≈4.5 ток/с), при 4 ГБ — 7–9.5 ток/с. Хосту нужно оставить ≥ 8 ГБ.
- COM1 → `\\.\pipe\aios-boot-com1` (клиент InOut + Asynchronous; читать в той же сессии PowerShell).

## Замеры (Hyper-V, i7-7700K, 4 vCPU, 4 ГБ, хост загружен ~45%)

| | pp, ток/с | tg, ток/с |
|---|---|---|
| llama-bench Qwen3-1.7B Q4_K_M, 4 потока | 70 | 9.5 |
| Веб-чат, ответ на русском (800 токенов промпта) | 80 | 6.9 |
| Вызов инструмента «Сколько свободной памяти?» → `free -m` | 67 | 7.5 |

## Что дальше

- Qwen3-Next-80B-A3B Q4_K_M: `/model install Q4_K_M` (48.4 ГБ на `/models`, места хватает). Для запуска нужно ≥ 16 ГБ RAM ВМ (лучше 32–48: веса mmap, активных параметров 3B, эксперты читаются с диска), `--cpu-moe`/`--n-cpu-moe`; на 4 vCPU ожидается порядка 1–3 ток/с.
- GUI: рабочий стол, проводник, терминал, окна приложений; запуск Windows-приложений (Wine) — задачи на будущее.
- Secure Boot: интерактивная регистрация MOK (см. выше).
- Подпись tarball ядра (gpg) при сборке не проверялась.

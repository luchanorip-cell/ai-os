# Рабочий стол

## Стек и почему

**LXQt 2.4 на композиторе labwc 0.20 (Wayland, рендер pixman)**, пакеты Alpine 3.24 community.

| Вариант | Итог |
|---|---|
| KDE Plasma 6.6 | ≈1 ГБ RAM в простое, KWin на llvmpipe в Hyper-V заметно тормозит — отклонён |
| Xfce 4.20 | X11, Wayland-сессия незрелая — отклонён |
| COSMIC 1.0 | молодой, тяжёлый, рассчитан на GPU — отклонён |
| Свой Qt/QML-шелл | месяцы работы над тем, что в LXQt уже есть — отклонён |
| **LXQt 2 + labwc** | лёгкий, Qt6 (как чат и настройки ИИ-ОС), панель с меню/таскбаром/треем работает в Wayland через wlroots foreign-toplevel, рабочий стол pcmanfm-qt через layer-shell — **выбран** |

## Что есть

- Рабочий стол pcmanfm-qt: обои «Aurora», ярлыки (Чат с ИИ, Проводник, Терминал, Редактор, Настройки, Домашняя папка, Компьютер), двойной щелчок, контекстное меню.
- Панель lxqt-panel снизу: меню «Пуск» (fancymenu: избранное, категории, поиск), быстрый запуск, панель задач, трей (уведомления, раскладка, сеть, звук, часы, питание).
- Приложения: проводник pcmanfm-qt, терминал qterminal (тема AIOS), редактор `aios-editor`, центр настроек `aios-settings` (Модель ИИ, Язык и регион, Клавиатура, Оформление, Экран, О системе), окно питания `aios-power`, чат `aios-chat` (обычное окно, Super+Space / Super+C, кнопка на панели).
- Единая тёмная тема (labwc, LXQt, Qt-палитра, qterminal), иконки Papirus-Dark + свои, шрифты Inter / JetBrains Mono, ru/en.
- Горячие клавиши: Super+E проводник, Super+T / Ctrl+Alt+T терминал, Super+I настройки, Super+R запуск, Super+D рабочий стол, Alt+Tab, Print — снимок экрана, Ctrl+Alt+Del — питание.

## Устройство

- Пакеты: `scripts/desktop/packages.txt`; удаляемое после apk: `scripts/desktop/prune.txt` (QtWebEngine, LLVM 21 для shiboken6, лишние Papirus — −530 МБ).
- Файлы ИИ-ОС поверх пакетов: `scripts/desktop/files/` (тема, обои, иконки, `.desktop`, `/usr/lib/aios-desktop/*`).
- Сборка: `scripts/desktop/build-sysroot.sh --alpine DIR --out S --tar system.tar.zst` (её вызывает `scripts/iso/make-iso.sh`).
- Сессия: `/init` → `gui-session.sh` (initramfs) → `/usr/lib/aios-desktop/session.sh` в sysroot: монтирует `/dev/shm`, берёт первого пользователя uid ≥ 1000 (созданного установщиком), запускает `setup.py` (конфиги в домашнем каталоге с меткой версии), `seatd` и `dbus-run-session labwc` от имени пользователя.
- Предпросмотр без ВМ: `scripts/desktop/headless-preview.sh --sysroot S start|shot F|run CMD|stop` (wlroots headless, pixman), заглушка API `scripts/desktop/tools/mock-aiosd.py`.

## Безопасность

- Служебная консоль tty2: `aios-console-login.py` — пароль администратора (группа wheel) из `/aios/sysroot/etc/shadow`, SHA-512 crypt; без установленной системы (live) — без пароля.
- `/sh` и `!команда` в текстовом чате tty1 — тоже по паролю администратора.
- `/api/power` — только с 127.0.0.1.

## Обновление установленной системы

`scripts/desktop/deploy/update-installed.sh DIR` (от root): проверка SHA256SUMS → снапшот `@` через `/api/snapshot` → новый sysroot рядом с переносом пользователей, паролей, имени хоста, часового пояса, раскладок и `/home` → замена `BOOTX64.EFI` (прежний — `BOOTX64-PREV.EFI`). `cleanup-prev.sh` удаляет старые sysroot после перезагрузки.

Откат: `echo <снапшот> > /aios/etc/rollback-to && reboot`; ядро — скопировать `BOOTX64-PREV.EFI` в `BOOTX64.EFI`; полностью — резервная копия VHDX.

Три вида обновления, в зависимости от того, что лежит рядом со скриптом:

- `system-desktop.tar.zst` — новый sysroot целиком, как описано выше;
- `overlay.tar.zst` — файлы рабочего стола накладываются поверх sysroot;
- только `BOOTX64.EFI` — заменяются ядро и initramfs (aiosd, llama-server), sysroot не трогается.

Если в обновлении есть ядро, а `/boot/efi` не смонтирован, скрипт останавливается до снапшота. После ошибки ESP возвращается в режим «только чтение». Ядро предыдущего обновления сохраняется как `BOOTX64-LAST.EFI`.

Диск обновления для ВМ собирает `scripts/desktop/deploy/make-update-disk.sh --efi BOOTX64.EFI --name upd20 --out aios-upd20.vhd`. Внутри: `go.sh`, `update-installed.sh`, `migrate-9router-url.py`, `SHA256SUMS`. Применение в ВМ от root:

```sh
mkdir -p /mnt/upd && tar xf /dev/sdb -C /mnt/upd && sh /mnt/upd/go.sh && reboot
```

`migrate-9router-url.py` нужен при переходе со сборок до 0.4.0. Если выбран профиль 9router, он переносит текущий адрес в `engine.providers.9router.base_url`, потому что адреса по умолчанию больше нет.

В Hyper-V без прав администратора файлы доставлялись в ВМ «сырым» VHD: tar + 512-байтовый футер фиксированного VHD, подключение к SCSI, `tar xf /dev/sdb`. Набор на консоли — `Send-AiosSlow` (TypeText теряет символы).

## Остановка генерации
- Пока модель отвечает, кнопка отправки в чате становится красной кнопкой «Стоп»; Esc делает то же.
- В чате (и в tty/веб-чате через /chat) `/stop`, `стоп`, `stop` не попадают в ленту: aiosd обрывает текущий ход.
- aiosd: `aios/gencancel.py` — запрос к модели через http.client (обрыв сокета, llama-server прекращает генерацию),
  shell-инструмент в своей группе процессов (SIGTERM → SIGKILL), `POST /api/stop`. Оборванный ход не пишется в историю.

## Внешний OpenAI-совместимый провайдер (необязательно)

Кроме встроенной модели можно подключить любой сервер с OpenAI-совместимым API — свой llama-server в локальной
сети, vLLM или прокси вроде 9router. Адреса по умолчанию нет, профиль включается только из конфига:

```yaml
# /aios/etc/aios.yaml
engine:
  providers:
    9router:
      base_url: https://llm.example.org/v1
      model: free
      tool_model: free_strong        # для запросов с инструментами
      token_file: /etc/aios/9router.key
```

- Ключ лежит отдельным файлом (600, root) и не попадает в конфиг, журнал и ленту чата.
- `/model 9router test` проверяет `/v1/models` и наличие ключа, ничего не переключая; `/model 9router` переключает.
- Пока выбран внешний провайдер, локальный llama-server остановлен и не занимает память; вернуться — `/model builtin`.

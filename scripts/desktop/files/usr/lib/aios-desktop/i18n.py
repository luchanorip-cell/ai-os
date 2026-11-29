"""Язык интерфейса ИИ-ОС: общий словарь строк ru/en и переменные локали сессии.

Один источник правды для собственных строк рабочего стола (ярлыки, меню labwc, трей, окно выключения,
приветствие) и для окружения сессии (LANG/LC_ALL/LANGUAGE). Язык берётся из /aios-etc/aios.yaml (ui.lang),
затем из ~/.config/aios/locale.env (пишет setup.py), затем из LANG. Без Qt — модуль используют и скрипты.
"""
import os
from xml.sax.saxutils import quoteattr

LANGS = ("ru", "en")
LOCALES = {"ru": "ru_RU.UTF-8", "en": "en_US.UTF-8"}
CFG = "/aios-etc/aios.yaml"
ENV_FILE = ".config/aios/locale.env"

STRINGS = {
    # каталоги пользователя и ярлыки
    "desktop": {"ru": "Рабочий стол", "en": "Desktop"},
    "docs": {"ru": "Документы", "en": "Documents"},
    "down": {"ru": "Загрузки", "en": "Downloads"},
    "pics": {"ru": "Изображения", "en": "Pictures"},
    "music": {"ru": "Музыка", "en": "Music"},
    "videos": {"ru": "Видео", "en": "Videos"},
    "chat": {"ru": "Чат с ИИ", "en": "AI chat"},
    "files": {"ru": "Проводник", "en": "Files"},
    "term": {"ru": "Терминал", "en": "Terminal"},
    "editor": {"ru": "Текстовый редактор", "en": "Text editor"},
    "settings": {"ru": "Настройки", "en": "Settings"},
    "home": {"ru": "Домашняя папка", "en": "Home"},
    "computer": {"ru": "Компьютер", "en": "Computer"},
    "power": {"ru": "Выключение", "en": "Power"},
    "desktops": {"ru": "Рабочий стол", "en": "Desktop"},
    "welcome": {"ru": "Добро пожаловать в ИИ-ОС", "en": "Welcome to AI-OS"},
    "hint": {"ru": "Super+Space — чат с ИИ, Super+E — проводник, Super+T — терминал",
             "en": "Super+Space — AI chat, Super+E — files, Super+T — terminal"},
    "readme": {"ru": "Прочти меня.txt", "en": "README.txt"},
    "os": {"ru": "ИИ-ОС", "en": "AI-OS"},
    # меню окна labwc (client-menu) и меню рабочего стола (root-menu)
    "minimize": {"ru": "Свернуть", "en": "Minimize"},
    "maximize": {"ru": "Развернуть", "en": "Maximize"},
    "fullscreen": {"ru": "Во весь экран", "en": "Fullscreen"},
    "always_on_top": {"ru": "Поверх всех окон", "en": "Always on top"},
    "move": {"ru": "Переместить", "en": "Move"},
    "resize": {"ru": "Изменить размер", "en": "Resize"},
    "decorations": {"ru": "Рамка окна", "en": "Decorations"},
    "close": {"ru": "Закрыть", "en": "Close"},
    "reconfigure": {"ru": "Перечитать настройки", "en": "Reconfigure"},
    # трей и уведомления
    "no_sound": {"ru": "Звуковое устройство не найдено", "en": "No sound device found"},
    "net_none": {"ru": "Нет сети", "en": "No network"},
    "net_up": {"ru": "Сеть подключена", "en": "Network connected"},
    "layout": {"ru": "Раскладка клавиатуры", "en": "Keyboard layout"},
    # окно выключения
    "pw_title": {"ru": "Завершение работы", "en": "Shut down"},
    "pw_off": {"ru": "Выключить", "en": "Shut down"},
    "pw_reboot": {"ru": "Перезагрузить", "en": "Restart"},
    "pw_lock": {"ru": "Заблокировать", "en": "Lock"},
    "pw_logout": {"ru": "Выйти из сеанса", "en": "Log out"},
    "pw_cancel": {"ru": "Отмена", "en": "Cancel"},
    # смена языка
    # чат: размышления модели (блок над ответом) и переключатель в настройках
    "thinking": {"ru": "Размышления", "en": "Thinking"},
    "thinking_wait": {"ru": "Размышляю…", "en": "Thinking…"},
    "show_thinking": {"ru": "Показывать размышления", "en": "Show thinking"},
    "show_thinking_d": {"ru": "Мысли модели отдельным сворачиваемым блоком над ответом (если модель их отдаёт). "
                              "В историю диалога они не попадают.",
                        "en": "The model's reasoning in a collapsible block above the answer (if the model returns it). "
                              "It is not sent back to the model."},
    "chat_view": {"ru": "Чат", "en": "Chat"},
    # страница «Память»
    "mem": {"ru": "Память", "en": "Memory"},
    "mem_sub": {"ru": "Что ИИ-ОС помнит о вас и о событиях системы. Закреплённое всегда видно ассистенту.",
                "en": "What AI-OS remembers about you and system events. Pinned items are always visible to the assistant."},
    "mem_search": {"ru": "Поиск в памяти", "en": "Search memory"},
    "mem_all": {"ru": "Все типы", "en": "All kinds"},
    "mem_all_src": {"ru": "Все источники", "en": "All sources"},
    "mem_k_chat": {"ru": "Диалоги", "en": "Chats"},
    "mem_k_fact": {"ru": "Факты", "en": "Facts"},
    "mem_k_preference": {"ru": "Предпочтения", "en": "Preferences"},
    "mem_k_event": {"ru": "События", "en": "Events"},
    "mem_k_note": {"ru": "Заметки", "en": "Notes"},
    "mem_s_chat": {"ru": "чат", "en": "chat"},
    "mem_s_panel": {"ru": "панель", "en": "panel"},
    "mem_s_askbar": {"ru": "строка ввода", "en": "ask bar"},
    "mem_s_watcher": {"ru": "наблюдатель окон", "en": "window watcher"},
    "mem_s_summary": {"ru": "выжимка", "en": "summary"},
    "mem_s_import": {"ru": "импорт", "en": "import"},
    "mem_s_system": {"ru": "система", "en": "system"},
    "mem_s_model": {"ru": "ассистент", "en": "assistant"},
    "mem_pin": {"ru": "Закрепить", "en": "Pin"},
    "mem_unpin": {"ru": "Открепить", "en": "Unpin"},
    "mem_edit": {"ru": "Изменить…", "en": "Edit…"},
    "mem_delete": {"ru": "Забыть", "en": "Forget"},
    "mem_older": {"ru": "Забыть старше (дней):", "en": "Forget older than (days):"},
    "mem_older_go": {"ru": "Забыть старые", "en": "Forget old"},
    "mem_export": {"ru": "Экспорт…", "en": "Export…"},
    "mem_import": {"ru": "Импорт…", "en": "Import…"},
    "mem_refresh": {"ru": "Обновить", "en": "Refresh"},
    "mem_stats": {"ru": "Записей: {total}, закреплено: {pinned}, за 7 дней: {last_7d}; поиск по смыслу: {backend}",
                  "en": "Items: {total}, pinned: {pinned}, last 7 days: {last_7d}; semantic search: {backend}"},
    "mem_confirm": {"ru": "Забыть выбранные записи ({n})? Это нельзя отменить.",
                    "en": "Forget the selected items ({n})? This cannot be undone."},
    "mem_confirm_old": {"ru": "Забыть все незакреплённые записи старше {d} дн.?",
                        "en": "Forget all unpinned items older than {d} days?"},
    "mem_done": {"ru": "Готово: изменено {n}", "en": "Done: {n} changed"},
    "mem_imported": {"ru": "Импорт: добавлено {added}, повторов {skipped}, ошибок {invalid}",
                     "en": "Import: {added} added, {skipped} duplicates, {invalid} invalid"},
    "mem_pinned_mark": {"ru": "закреплено", "en": "pinned"},
    # чаты и очередь задач
    "chats": {"ru": "Чаты", "en": "Chats"},
    "chat_new": {"ru": "Новый чат", "en": "New chat"},
    "chat_rename": {"ru": "Переименовать…", "en": "Rename…"},
    "chat_rename_q": {"ru": "Новое название чата:", "en": "New chat name:"},
    "chat_delete": {"ru": "Удалить чат…", "en": "Delete chat…"},
    "chat_delete_q": {"ru": "Удалить чат «{title}» и его историю? Общая память останется. Это нельзя отменить.",
                      "en": "Delete chat “{title}” and its history? Shared memory stays. This cannot be undone."},
    "chat_clear": {"ru": "Очистить историю чата", "en": "Clear chat history"},
    "queue": {"ru": "Очередь", "en": "Queue"},
    "queue_n": {"ru": "В очереди: {n}", "en": "Queued: {n}"},
    "queue_running": {"ru": "Выполняется: {text}", "en": "Running: {text}"},
    "queue_edit": {"ru": "Изменить", "en": "Edit"},
    "queue_edit_q": {"ru": "Текст задачи:", "en": "Task text:"},
    "queue_now": {"ru": "Выполнить сейчас (сразу после текущей)", "en": "Run now (right after the current one)"},
    "queue_remove": {"ru": "Убрать из очереди", "en": "Remove from queue"},
    "queue_clear": {"ru": "Очистить очередь", "en": "Clear queue"},
    "queue_added": {"ru": "Поставлено в очередь — выполню после текущей задачи", "en": "Queued — will run after the current task"},
    "queue_hint": {"ru": "Пока модель отвечает, новые сообщения встают в очередь", "en": "While the model is busy, new messages are queued"},
    "lang_applying": {"ru": "Перезапускаю панель и рабочий стол на русском…",
                      "en": "Restarting the panel and desktop in English…"},
    "lang_note": {"ru": "Уже открытые программы перейдут на русский после повторного запуска.",
                  "en": "Programs that are already open switch to English after you reopen them."},
}


def norm(code) -> str:
    """'ru', 'ru_RU.UTF-8', 'EN' → 'ru'/'en'; неизвестное — 'ru' (язык по умолчанию ИИ-ОС)."""
    c = str(code or "").strip().lower()
    return "en" if c.startswith("en") else "ru"


def tr(key: str, lang: str | None = None, **fmt) -> str:
    s = STRINGS[key][norm(lang if lang is not None else current())]
    return s.format(**fmt) if fmt else s


def table(lang: str) -> dict:
    """Все строки на одном языке: {'chat': 'Чат с ИИ', ...} — для старого кода вида t['chat']."""
    l = norm(lang)
    return {k: v[l] for k, v in STRINGS.items()}


def locale_env(lang: str) -> dict:
    """Переменные локали сессии. LANGUAGE — список с запасным языком (gettext: labwc, GTK)."""
    l = norm(lang)
    loc = LOCALES[l]
    return {"LANG": loc, "LC_ALL": loc, "LANGUAGE": f"{loc.split('.')[0]}:{l}"}


def env_file_text(lang: str) -> str:
    return "".join(f"{k}={v}\n" for k, v in locale_env(lang).items())


def parse_env_file(text: str) -> dict:
    out = {}
    for ln in text.splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#") and "=" in ln:
            k, v = ln.split("=", 1)
            out[k.strip().removeprefix("export ").strip()] = v.strip().strip('"').strip("'")
    return out


def config_lang(path: str = CFG):
    """ui.lang из aios.yaml (без PyYAML — простой разбор блока ui:), None если нет."""
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return None
    try:
        import yaml
        v = ((yaml.safe_load(text) or {}).get("ui") or {}).get("lang")
        return norm(v) if v else None
    except Exception:  # noqa: BLE001
        pass
    in_ui = False
    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if not ln.startswith((" ", "\t")):
            in_ui = ln.split(":", 1)[0].strip() == "ui"
        elif in_ui and ln.strip().startswith("lang:"):
            return norm(ln.split(":", 1)[1].strip().strip('"\''))
    return None


def current(home: str | None = None, cfg: str = CFG) -> str:
    """Текущий язык: конфиг aiosd → ~/.config/aios/locale.env → LANG."""
    v = config_lang(cfg)
    if v:
        return v
    home = home or os.environ.get("HOME", "")
    try:
        env = parse_env_file(open(os.path.join(home, ENV_FILE), encoding="utf-8").read())
        if env.get("LANG"):
            return norm(env["LANG"])
    except OSError:
        pass
    return norm(os.environ.get("LANG", "ru"))


def labwc_menu_xml(lang: str, run: str = "aios-run") -> str:
    """menu.xml labwc: меню рабочего стола и меню окна на выбранном языке.

    Своё client-menu вместо встроенного: встроенные подписи labwc берёт из gettext и окружения композитора,
    которое не меняется до перезапуска сеанса; menu.xml перечитывается по SIGHUP (labwc --reconfigure).
    """
    t = table(lang)
    a = quoteattr

    def item(label, command):
        return f'<item label={a(label)}><action name="Execute" command={a(f"{run} {command}")}/></item>'

    def act(label, action, extra=""):
        return f'<item label={a(label)}><action name="{action}"{extra}/></item>'
    root = [item(t["chat"], "aios-chat --toggle"), item(t["files"], "pcmanfm-qt"), item(t["term"], "qterminal"),
            item(t["settings"], "aios-settings"), "<separator/>", item(t["power"], "aios-power")]
    client = [act(t["minimize"], "Iconify"), act(t["maximize"], "ToggleMaximize"),
              act(t["fullscreen"], "ToggleFullscreen"), act(t["always_on_top"], "ToggleAlwaysOnTop"),
              act(t["move"], "Move"), act(t["resize"], "Resize"), act(t["decorations"], "ToggleDecorations"),
              "<separator/>", act(t["close"], "Close")]
    return ('<?xml version="1.0"?>\n<openbox_menu>\n'
            f'<menu id="root-menu" label={a(t["os"])}>\n' + "\n".join(root) + "\n</menu>\n"
            '<menu id="client-menu">\n' + "\n".join(client) + "\n</menu>\n</openbox_menu>\n")

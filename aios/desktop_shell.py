"""Настройки и модели данных рабочего стола без зависимости от композитора."""

import math
import re
import shlex
import xml.etree.ElementTree as ET
from dataclasses import dataclass

MODIFIER_ORDER = ["W", "A", "C", "S"]
RESERVED_KEYS = ["W-space"]
ACTIONS = ["terminal", "files", "launcher", "chat", "settings", "lock", "close", "tile-left", "tile-right",
           "maximize", "next-window", "screenshot", "notifications", "next-workspace"]
DEFAULT_SHORTCUTS = {
    action: dict(keys=keys, action=action, title=title)
    for action, keys, title in (
        ("terminal", "W-Return", "Открыть терминал"), ("files", "W-e", "Открыть проводник"),
        ("launcher", "W-d", "Поиск приложений"), ("chat", "W-c", "Открыть чат"),
        ("settings", "W-comma", "Настройки"), ("lock", "W-l", "Заблокировать экран"),
        ("close", "A-F4", "Закрыть окно"), ("tile-left", "W-Left", "Окно влево"),
        ("tile-right", "W-Right", "Окно вправо"), ("maximize", "W-Up", "Развернуть окно"),
        ("next-window", "A-Tab", "Следующее окно"), ("screenshot", "Print", "Снимок экрана"),
        ("notifications", "W-n", "Центр уведомлений"), ("next-workspace", "W-C-Right", "Следующий рабочий стол"),
    )
}
DEFAULT_PANEL = dict(position="bottom", height=48, left=["launcher", "workspaces"], center=["chat"],
                     right=["layout-indicator", "network", "volume", "battery", "notifications", "clock"])
KNOWN_WIDGETS = frozenset({"launcher", "workspaces", "tasklist", "chat", "layout-indicator", "network", "volume",
                           "battery", "notifications", "clock", "tray"})
_COMMANDS = {action: f"aios-{action}" for action in
             ("files", "launcher", "chat", "settings", "lock", "screenshot", "notifications")}
_COMMANDS["terminal"] = "foot"
_WINDOW_ACTIONS = {
    "close": dict(name="Close"), "maximize": dict(name="ToggleMaximize"), "next-window": dict(name="NextWindow"),
    "tile-left": dict(name="SnapToEdge", direction="left"), "tile-right": dict(name="SnapToEdge", direction="right"),
    "next-workspace": dict(name="GoToDesktop", to="right"),
}
_RU_KEYS = "йцукенгшщзхъфывапролджэячсмитьбю"
_EN_KEYS = "qwertyuiop[]asdfghjkl;'zxcvbnm,."
_KEYMAP = str.maketrans({
    **dict(zip(_RU_KEYS, _EN_KEYS)),
    **dict(zip(_EN_KEYS, _RU_KEYS)),
    **dict(zip(_RU_KEYS.upper(), _EN_KEYS.upper())),
    **{en.upper(): ru.upper() for en, ru in zip(_EN_KEYS, _RU_KEYS) if en.isalpha()},
})
_FIELD_CODE = re.compile(r"%([%fFuUdDnNickvm])")
_XML_INVALID = re.compile(r"[^\t\r\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_URGENCY_TIMEOUT_MS = {"low": 3000, "normal": 5000, "critical": 0}


class ShellError(Exception):
    """Не удалось разобрать данные или настройки оболочки."""


def normalize_keys(keys: str) -> str:
    if not isinstance(keys, str) or any(c.isspace() for c in keys) or _XML_INVALID.search(keys):
        raise ShellError("Горячая клавиша должна быть строкой без пробелов и управляющих символов.")
    *mods, key = keys.split("-")
    if not key or not set(mods) <= set(MODIFIER_ORDER) or len(mods) != len(set(mods)):
        raise ShellError("Нужна клавиша с неповторяющимися модификаторами W, A, C, S.")
    return "-".join([*(mod for mod in MODIFIER_ORDER if mod in mods), key.lower()])


def find_conflicts(shortcuts: dict, reserved: list[str] | None = None) -> list[dict]:
    taken = {normalize_keys(key) for key in (RESERVED_KEYS if reserved is None else reserved)}
    bindings = {}
    for name, record in shortcuts.items():
        if not isinstance(name, str) or not isinstance(record, dict):
            raise ShellError("У каждой привязки должны быть строковый id и параметры.")
        bindings.setdefault(normalize_keys(record.get("keys")), []).append(name)
    return [dict(keys=key, ids=sorted(ids) + (["<reserved>"] if key in taken else []))
            for key, ids in sorted(bindings.items()) if len(ids) > 1 or key in taken]


def render_labwc_rc(shortcuts: dict, *, theme_name: str = "dark", font: str = "Inter", font_size: int = 11) -> str:
    conflicts = find_conflicts(shortcuts)
    if conflicts:
        raise ShellError("Конфликты горячих клавиш: " + ", ".join(item["keys"] for item in conflicts))
    if any(not isinstance(value, str) or not value or _XML_INVALID.search(value) for value in (theme_name, font)):
        raise ShellError("Укажите допустимые имена шрифта и темы.")
    if type(font_size) is not int or font_size <= 0:
        raise ShellError("Размер шрифта должен быть положительным целым числом.")
    root = ET.Element("labwc_config")
    theme = ET.SubElement(root, "theme")
    ET.SubElement(theme, "name").text = f"aios-{theme_name}"
    font_node = ET.SubElement(theme, "font")
    ET.SubElement(font_node, "name").text = font
    ET.SubElement(font_node, "size").text = str(font_size)
    keyboard = ET.SubElement(root, "keyboard")
    for record in shortcuts.values():
        action = record.get("action")
        if action not in ACTIONS:
            raise ShellError("Неизвестное действие горячей клавиши.")
        binding = ET.SubElement(keyboard, "keybind", key=record["keys"])
        if action in _COMMANDS:
            node = ET.SubElement(binding, "action", name="Execute")
            ET.SubElement(node, "command").text = _COMMANDS[action]
        else:
            ET.SubElement(binding, "action", _WINDOW_ACTIONS[action])
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode") + "\n"


def _localized(values: dict, key: str, locale: str, default: str = "") -> str:
    # Поддерживаем как ru_RU, так и локаль окружения ru_RU.UTF-8.
    locale = locale.split(".", 1)[0]
    for name in dict.fromkeys((locale, locale.split("_", 1)[0])):
        if values.get(f"{key}[{name}]"):
            return values[f"{key}[{name}]"]
    return default


def _desktop_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def parse_desktop_entry(text: str, locale: str = "ru") -> dict | None:
    data = {}
    section = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if section:
                break
            section = line == "[Desktop Entry]"
        elif section:
            key, sep, value = line.partition("=")
            if sep:
                data[key.strip()] = value.strip()
    if (data.get("Type") != "Application" or not data.get("Name") or not data.get("Exec")
            or any(data.get(key, "").lower() == "true" for key in ("Hidden", "NoDisplay"))):
        return None
    return dict(name=_localized(data, "Name", locale, data["Name"]), exec=data["Exec"], icon=data.get("Icon", ""),
                categories=_desktop_list(data.get("Categories", "")),
                keywords=_desktop_list(data.get("Keywords", "")) + _desktop_list(_localized(data, "Keywords", locale)),
                terminal=data.get("Terminal", "").lower() == "true")


def clean_exec(exec_line: str) -> list[str]:
    if not isinstance(exec_line, str) or "\x00" in exec_line:
        raise ShellError("Строка Exec должна быть текстом без нулевых символов.")
    try:
        words = shlex.split(exec_line)
    except ValueError:
        raise ShellError("Некорректные кавычки или экранирование в Exec.") from None
    argv = []
    for word in words:
        clean = _FIELD_CODE.sub(lambda match: "%" if match[1] == "%" else "", word)
        if clean or word == "":
            argv.append(clean)
    if not argv or not argv[0]:
        raise ShellError("Нет команды запуска приложения.")
    return argv


def _boundaries(text: str) -> list[bool]:
    return [index == 0 or text[index - 1].isspace() or text[index - 1] in "-_."
            for index in range(len(text))]


def fuzzy_score(query: str, text: str) -> float:
    query, text = query.casefold(), text.casefold()
    if not query or query == text:
        return 1.0
    if len(query) > len(text):
        return 0.0
    coverage = len(query) / len(text)
    if text.startswith(query):
        return 0.90 + 0.08 * coverage
    starts = _boundaries(text)
    if any(boundary and text.startswith(query, i) for i, boundary in enumerate(starts)):
        return 0.75 + 0.09 * coverage
    if query in text:
        return 0.60 + 0.09 * coverage

    # Для всех возможных выравниваний ищем лучшее: балл за начало слова
    # и за соседство с предыдущим совпавшим символом. -1 означает «нет пути».
    previous = [int(starts[i]) if char == query[0] else -1 for i, char in enumerate(text)]
    for wanted in query[1:]:
        best_earlier = -1
        current = [-1] * len(text)
        for i, char in enumerate(text):
            if i >= 2:
                best_earlier = max(best_earlier, previous[i - 2])
            if char == wanted:
                adjacent = previous[i - 1] + 1 if i and previous[i - 1] >= 0 else -1
                best = max(best_earlier, adjacent)
                if best >= 0:
                    current[i] = best + starts[i]
        previous = current
    best = max(previous)
    if best < 0:
        return 0.0
    return 0.20 + 0.20 * best / (2 * len(query)) + 0.15 * coverage


def swap_layout(text: str) -> str:
    return text.translate(_KEYMAP)


def search_apps(apps: list[dict], query: str, *, usage: dict | None = None, limit: int = 8) -> list[dict]:
    if type(limit) is not int or limit < 1:
        raise ShellError("Лимит результатов должен быть положительным целым числом.")
    history = usage if usage is not None else {}
    query = query.strip()
    corrected = swap_layout(query)
    matches = []
    for app in apps:
        name, app_id = app["name"], app["id"]
        count = history.get(app_id, 0)
        if query:
            score = max(fuzzy_score(query, name), 0.9 * fuzzy_score(corrected, name),
                        0.8 * max((fuzzy_score(query, key) for key in app.get("keywords", [])), default=0.0))
            if score == 0:
                continue
            score *= 1 + 0.05 * min(count, 10)
        else:
            score = count
        matches.append(((-score, name.lower(), app_id), app))
    matches.sort(key=lambda match: match[0])
    return [app for _, app in matches[:limit]]


@dataclass
class _Notice:
    id: int
    app: str
    summary: str
    body: str
    urgency: str
    count: int
    shown_at: float
    expires_at: float | None

    def public(self) -> dict:
        return dict(id=self.id, app=self.app, summary=self.summary, body=self.body, urgency=self.urgency,
                    count=self.count, expires_at=self.expires_at)


class NotificationCenter:
    """Активная очередь и независимая ограниченная история уведомлений."""

    def __init__(self, max_visible: int = 3, history_limit: int = 200):
        if any(type(limit) is not int or limit < 0 for limit in (max_visible, history_limit)):
            raise ShellError("Лимиты уведомлений должны быть неотрицательными целыми числами.")
        self._max_visible = max_visible
        self._history_limit = history_limit
        self._active: dict[int, _Notice] = {}
        self._history: dict[int, _Notice] = {}
        self._next_id = 1
        self._last_read = 0
        self._dnd = False

    def _expire(self, now: float) -> None:
        if type(now) not in (float, int) or not math.isfinite(now):
            raise ShellError("Время уведомления должно быть конечным числом.")
        for notice_id, notice in list(self._active.items()):
            if notice.expires_at is not None and notice.expires_at <= now:
                del self._active[notice_id]

    def notify(self, app: str, summary: str, body: str = "", urgency: str = "normal",
               timeout_ms: int | None = None, now: float = 0.0, replaces_id: int | None = None) -> int:
        if urgency not in ("low", "normal", "critical"):
            raise ShellError("Срочность должна быть low, normal или critical.")
        duration = _URGENCY_TIMEOUT_MS[urgency] if timeout_ms is None or urgency == "critical" else timeout_ms
        if type(duration) is not int or duration < 0:
            raise ShellError("Таймаут должен быть неотрицательным целым числом миллисекунд.")
        self._expire(now)
        notice = None
        count = 1
        if replaces_id is not None:
            notice = self._active.get(replaces_id)
        else:
            duplicates = (item for item in self._active.values()
                          if (item.app, item.summary, item.body) == (app, summary, body)
                          and 0 <= now - item.shown_at <= 5.0)
            notice = max(duplicates, key=lambda item: (item.shown_at, item.id), default=None)
            if notice is not None:
                count = notice.count + 1
        if notice is None:
            notice_id = self._next_id
            self._next_id += 1
        else:
            notice_id = notice.id
        item = _Notice(notice_id, app, summary, body, urgency, count, now, now + duration / 1000 if duration else None)
        self._active[notice_id] = item
        if notice is None or notice_id in self._history:
            self._history[notice_id] = item
            if len(self._history) > self._history_limit:
                del self._history[next(iter(self._history))]
        return notice_id

    def visible(self, now: float) -> list[dict]:
        self._expire(now)
        candidates = [item for item in self._active.values()
                      if item.shown_at <= now and (not self._dnd or item.urgency == "critical")]
        candidates.sort(key=lambda item: (item.urgency == "critical", item.shown_at, item.id), reverse=True)
        return [item.public() for item in candidates[:self._max_visible]]

    def dismiss(self, id: int) -> bool:
        return self._active.pop(id, None) is not None

    def history(self) -> list[dict]:
        return [item.public() for item in reversed(self._history.values())]

    def set_dnd(self, flag: bool) -> None:
        self._dnd = flag

    def unread(self) -> int:
        return sum(notice_id > self._last_read for notice_id in self._history)

    def mark_all_read(self) -> None:
        self._last_read = self._next_id - 1


def validate_panel(cfg: dict) -> list[str]:
    if not isinstance(cfg, dict):
        return ["Настройки панели должны быть словарём."]
    errors = []
    if cfg.get("position") not in ("top", "bottom"):
        errors.append("Панель должна располагаться сверху или снизу.")
    height = cfg.get("height")
    if type(height) is not int or not 32 <= height <= 72:
        errors.append("Высота панели должна быть целым числом от 32 до 72.")
    widgets = set()
    for section in ("left", "center", "right"):
        items = cfg.get(section)
        if not isinstance(items, list):
            errors.append(f"Для секции {section} нужен список виджетов.")
            continue
        for widget in items:
            if not isinstance(widget, str) or widget not in KNOWN_WIDGETS:
                errors.append(f"Неизвестный виджет в секции {section}.")
            elif widget in widgets:
                errors.append(f"Виджет {widget} указан несколько раз.")
            else:
                widgets.add(widget)
    errors.extend(f"Нет обязательного виджета {widget}." for widget in
                  sorted({"launcher", "chat", "clock", "layout-indicator"} - widgets))
    return errors


def chat_geometry(screen_w: int, screen_h: int, *, panel_h: int = 48, panel_position: str = "bottom") -> dict:
    if (any(type(dim) is not int for dim in (screen_w, screen_h, panel_h))
            or panel_h < 0 or panel_position not in ("top", "bottom")):
        raise ShellError("Нужны целые размеры экрана и позиция панели сверху или снизу.")
    margin = 24
    available = screen_h - panel_h - 2 * margin
    if screen_w < 480 or available < 240:
        raise ShellError("На экране не хватает места для чата.")
    width, height = min(960, int(screen_w * 0.9)), min(720, available)
    y = margin + (available - height) // 2 + (panel_h if panel_position == "top" else 0)
    return dict(x=(screen_w - width) // 2, y=y, width=width, height=height)

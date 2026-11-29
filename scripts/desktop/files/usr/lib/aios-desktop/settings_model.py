"""
Центр настроек ИИ-ОС: реестр страниц с поиском, окно «О системе»,
форматирование размеров и времени, QSS-стиль и контраст WCAG.
Только стандартная библиотека.
"""

import copy
import math
import re

PAGES = [
    {"id": "appearance", "title": "Оформление", "keywords": ["тема", "обои", "цвет", "шрифт", "theme", "wallpaper"]},
    {"id": "display", "title": "Экран", "keywords": ["разрешение", "масштаб", "яркость", "resolution", "scale"]},
    {"id": "network", "title": "Сеть", "keywords": ["wi-fi", "wifi", "dns", "прокси", "proxy", "ethernet"]},
    {"id": "sound", "title": "Звук", "keywords": ["громкость", "микрофон", "volume"]},
    {"id": "keyboard", "title": "Клавиатура", "keywords": ["раскладка", "сочетания", "горячие клавиши", "layout", "shortcut"]},
    {"id": "assistant", "title": "Ассистент", "keywords": ["модель", "9router", "подтверждения", "память", "model", "memory"]},
    {"id": "updates", "title": "Обновления", "keywords": ["снапшот", "откат", "update", "snapshot"]},
    {"id": "users", "title": "Пользователи", "keywords": ["пароль", "вход", "блокировка", "password", "lock"]},
    {"id": "about", "title": "О системе", "keywords": ["версия", "память", "процессор", "version", "about"]},
]

DEFAULT_PALETTE = {
    "bg": "#0f1020",
    "surface": "#1a1b2e",
    "fg": "#e6e6f0",
    "accent": "#7c5cff",
    "radius": 10,
}


class SettingsError(Exception):
    pass


def _norm(s: str) -> str:
    return s.lower().replace("ё", "е").strip()


def page_registry(extra: list[dict] | None = None) -> list[dict]:
    result = copy.deepcopy(PAGES)
    existing_ids = {p["id"] for p in result}

    if extra:
        for page in extra:
            pid = page.get("id", "")
            if not re.match(r"^[a-z][a-z0-9-]*$", pid):
                raise SettingsError(f"invalid id: {pid!r}")
            title = page.get("title", "")
            if not title or not title.strip():
                raise SettingsError(f"title must be non-empty")
            if pid in existing_ids:
                raise SettingsError(f"duplicate id: {pid}")
            existing_ids.add(pid)
            result.append(dict(page))

    return result


def search_settings(query: str, pages: list[dict] | None = None) -> list[str]:
    if pages is None:
        pages = page_registry()

    nq = _norm(query)
    if not nq:
        return []

    scored = []
    for i, page in enumerate(pages):
        title = _norm(page["title"])
        keywords = [_norm(k) for k in page.get("keywords", [])]

        score = 0

        # Title exact match: 100
        if title == nq:
            score = max(score, 100)
        # Title starts with query: 80
        if title.startswith(nq):
            score = max(score, 80)

        # Keyword exact: 60, keyword starts: 40
        for kw in keywords:
            if kw == nq:
                score = max(score, 60)
            elif kw.startswith(nq):
                score = max(score, 40)

        # Query substring of title: 30
        if nq in title:
            score = max(score, 30)

        # Query substring of keyword: 20
        for kw in keywords:
            if nq in kw:
                score = max(score, 20)

        if score > 0:
            scored.append((score, i, page["id"]))

    # Sort by score desc, then by original order
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [s[2] for s in scored]


def human_bytes(n: int, lang: str = "ru") -> str:
    if n < 0:
        raise SettingsError("n must be >= 0")
    if lang not in ("ru", "en"):
        raise SettingsError(f"unknown lang: {lang}")

    units_ru = ["Б", "КБ", "МБ", "ГБ", "ТБ"]
    units_en = ["B", "KB", "MB", "GB", "TB"]
    units = units_ru if lang == "ru" else units_en
    sep = "," if lang == "ru" else "."

    if n < 1024:
        return f"{n} {units[0]}"

    # Find appropriate unit
    val = n
    unit_idx = 0
    for i in range(1, len(units)):
        if val >= 1024:
            val = val / 1024
            unit_idx = i
        else:
            break

    # Format with one decimal
    int_part = int(val)
    frac = val - int_part
    frac_digit = int(round(frac * 10))
    if frac_digit >= 10:
        int_part += 1
        frac_digit = 0

    return f"{int_part}{sep}{frac_digit} {units[unit_idx]}"


def human_uptime(seconds: float, lang: str = "ru") -> str:
    total_minutes = int(seconds) // 60
    hours = total_minutes // 60
    minutes = total_minutes % 60
    days = hours // 24
    hours = hours % 24

    if lang == "ru":
        if days > 0:
            return f"{days} д {hours} ч {minutes:02d} мин"
        elif hours > 0:
            return f"{hours} ч {minutes:02d} мин"
        else:
            return f"{minutes} мин"
    else:
        if days > 0:
            return f"{days} d {hours} h {minutes:02d} min"
        elif hours > 0:
            return f"{hours} h {minutes:02d} min"
        else:
            return f"{minutes} min"


def about_info(os_release: str, meminfo: str, cpuinfo: str, kernel: str,
               build_commit: str, uptime_s: float, lang: str = "ru") -> dict:
    # Parse os_release
    os_data = {}
    for line in os_release.split("\n"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        # Strip quotes
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]
        os_data[key] = val

    name = os_data.get("PRETTY_NAME") or os_data.get("NAME") or "ИИ-ОС"
    version = os_data.get("VERSION_ID", "")

    # Parse cpuinfo
    cpu_lines = []
    for line in cpuinfo.split("\n"):
        if line.strip().startswith("model name"):
            _, _, val = line.partition(":")
            cpu_lines.append(val.strip())
    if cpu_lines:
        cpu = cpu_lines[0]
        if len(cpu_lines) > 1:
            cpu += f" × {len(cpu_lines)}"
    else:
        cpu = ""

    # Parse meminfo
    memory = ""
    for line in meminfo.split("\n"):
        if line.strip().startswith("MemTotal"):
            _, _, val = line.partition(":")
            parts = val.strip().split()
            if parts:
                try:
                    kb = int(parts[0])
                    memory = human_bytes(kb * 1024, lang)
                except ValueError:
                    pass
            break

    uptime = human_uptime(uptime_s, lang)
    build = build_commit[:7] if build_commit else ""

    return {
        "name": name,
        "version": version,
        "kernel": kernel,
        "cpu": cpu,
        "memory": memory,
        "uptime": uptime,
        "build": build,
    }


def _srgb_to_linear(c: float) -> float:
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    hex_color = hex_color.strip()
    if not re.match(r"^#[0-9a-fA-F]{6}$", hex_color):
        raise SettingsError(f"invalid color: {hex_color}")
    r = int(hex_color[1:3], 16) / 255
    g = int(hex_color[3:5], 16) / 255
    b = int(hex_color[5:7], 16) / 255
    return 0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b)


def contrast_ratio(c1: str, c2: str) -> float:
    l1 = _relative_luminance(c1)
    l2 = _relative_luminance(c2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    ratio = (lighter + 0.05) / (darker + 0.05)
    return round(ratio, 2)


def check_palette(palette: dict) -> list[str]:
    warnings = []
    fg = palette.get("fg", "")
    bg = palette.get("bg", "")
    surface = palette.get("surface", "")
    accent = palette.get("accent", "")

    if fg and bg:
        if contrast_ratio(fg, bg) < 4.5:
            warnings.append("fg/bg")

    if fg and surface:
        if contrast_ratio(fg, surface) < 4.5:
            warnings.append("fg/surface")

    if accent and bg:
        if contrast_ratio(accent, bg) < 3:
            warnings.append("accent/bg")

    return warnings


def qt_stylesheet(palette: dict | None = None) -> str:
    p = dict(DEFAULT_PALETTE)
    if palette:
        p.update(palette)

    # Validate colors
    for key in ("bg", "surface", "fg", "accent"):
        val = p.get(key, "")
        if not re.match(r"^#[0-9a-fA-F]{6}$", str(val)):
            raise SettingsError(f"invalid color for {key}: {val}")

    radius = p.get("radius", 10)
    if not isinstance(radius, int) or isinstance(radius, bool):
        raise SettingsError(f"radius must be int, got {type(radius)}")
    if radius < 0 or radius > 24:
        raise SettingsError(f"radius must be 0..24, got {radius}")

    bg = p["bg"]
    surface = p["surface"]
    fg = p["fg"]
    accent = p["accent"]

    blocks = [
        f"QWidget {{ background-color: {bg}; color: {fg}; }}",
        f"QPushButton {{ background-color: {surface}; color: {fg}; border: none; border-radius: {radius}px; padding: 6px 14px; }}",
        f"QPushButton:hover {{ background-color: {accent}; }}",
        f"QLineEdit, QTextEdit, QPlainTextEdit {{ background-color: {surface}; color: {fg}; border: 1px solid {surface}; border-radius: {radius}px; padding: 6px; }}",
        f"QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {accent}; }}",
        f"QScrollBar:vertical {{ background: {bg}; width: 8px; }}",
        f"QScrollBar::handle:vertical {{ background: {surface}; border-radius: 4px; }}",
        f"QToolTip {{ background-color: {surface}; color: {fg}; border: 1px solid {accent}; }}",
    ]

    return "\n".join(blocks) + "\n"

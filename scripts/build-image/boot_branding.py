"""
Брендирование загрузки ИИ-ОС: тема GRUB (theme.txt), проверка цветов и шрифтов,
фрагмент grub.cfg для графического меню, тихая строка ядра и расчёт прогресса
заставки загрузки. Только стандартная библиотека.
"""

import re

DEFAULT_THEME = {
    "title": "ИИ-ОС",
    "background": "background.png",
    "font": "Inter Regular 16",
    "fg": "#e6e6f0",
    "accent": "#7c5cff",
    "bg": "#0b0b1a",
}

STAGES = [
    ("kernel", 5, "Запуск ядра"),
    ("initramfs", 15, "Подготовка системы"),
    ("disk", 30, "Подключение диска"),
    ("network", 45, "Сеть"),
    ("aiosd", 60, "Запуск помощника"),
    ("sysroot", 75, "Рабочий стол"),
    ("session", 90, "Вход"),
    ("ready", 100, "Готово"),
]


class BrandError(Exception):
    pass


_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FONT_RE = re.compile(r"^.+ (\d+)$")
_BG_EXT_RE = re.compile(r"\.(png|jpg|tga)$")


def validate_theme(theme: dict) -> list[str]:
    errors = []
    for key in DEFAULT_THEME:
        if key not in theme:
            errors.append(f"{key}: missing required key")
    if errors:
        return errors

    # fg, accent, bg — #rrggbb
    for key in ("fg", "accent", "bg"):
        val = theme[key]
        if not _COLOR_RE.match(str(val)):
            errors.append(f"{key}: must be #rrggbb, got '{val}'")

    # title — non-empty, <= 40 chars
    title = theme.get("title", "")
    if not str(title).strip():
        errors.append("title: must be non-empty")
    elif len(str(title).strip()) > 40:
        errors.append("title: must be <= 40 characters")

    # font — "name size", size 8..72
    font = str(theme.get("font", ""))
    m = _FONT_RE.match(font)
    if not m:
        errors.append(f"font: must be 'name size', got '{font}'")
    else:
        size = int(m.group(1))
        if size < 8 or size > 72:
            errors.append(f"font: size must be 8..72, got {size}")

    # background — .png/.jpg/.tga, no / or ..
    bg = str(theme.get("background", ""))
    if not _BG_EXT_RE.search(bg):
        errors.append(f"background: must end with .png, .jpg, or .tga")
    elif "/" in bg or ".." in bg:
        errors.append(f"background: must not contain / or ..")

    return errors


def grub_theme_txt(theme: dict | None = None) -> str:
    t = dict(DEFAULT_THEME)
    if theme:
        t.update(theme)
    errs = validate_theme(t)
    if errs:
        raise BrandError("; ".join(errs))

    lines = [f"# {t['title']} GRUB theme"]
    lines.append(f'title-text: ""')
    lines.append(f'desktop-image: "{t["background"]}"')
    lines.append(f'desktop-color: "{t["bg"]}"')
    lines.append(f'terminal-font: "{t["font"]}"')
    lines.append("")

    # boot_menu component
    lines.append("+ boot_menu {")
    lines.append('  left = 30%')
    lines.append('  top = 35%')
    lines.append('  width = 40%')
    lines.append('  height = 30%')
    lines.append(f'  item_font = "{t["font"]}"')
    lines.append(f'  item_color = "{t["fg"]}"')
    lines.append(f'  selected_item_color = "{t["accent"]}"')
    lines.append('  item_height = 36')
    lines.append('  item_spacing = 8')
    lines.append("}")
    lines.append("")

    # label component
    lines.append("+ label {")
    lines.append('  top = 20%')
    lines.append('  left = 0')
    lines.append('  width = 100%')
    lines.append('  align = "center"')
    lines.append(f'  text = "{t["title"]}"')
    lines.append(f'  color = "{t["fg"]}"')
    lines.append(f'  font = "{t["font"]}"')
    lines.append("}")
    lines.append("")

    # progress_bar component
    lines.append("+ progress_bar {")
    lines.append('  id = "__timeout__"')
    lines.append('  left = 30%')
    lines.append('  top = 70%')
    lines.append('  width = 40%')
    lines.append('  height = 6')
    lines.append(f'  fg_color = "{t["accent"]}"')
    lines.append(f'  bg_color = "{t["bg"]}"')
    lines.append("}")
    lines.append("")  # trailing newline

    return "\n".join(lines)


def parse_theme(text: str) -> dict:
    globals_dict = {}
    components = []
    in_component = False
    current_type = None
    current_props = {}

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if in_component:
            if stripped == "}":
                components.append({"type": current_type, "props": current_props})
                in_component = False
                current_type = None
                current_props = {}
                continue

            if stripped.startswith("+"):
                raise BrandError("nested component")

            if "=" not in stripped:
                raise BrandError(f"line without '=' inside component: {stripped!r}")

            key, _, val = stripped.partition("=")
            key = key.strip()
            val = val.strip()
            # Strip quotes
            if val.startswith('"') and val.endswith('"'):
                val = val[1:-1]
            current_props[key] = val
        else:
            if stripped.startswith("+"):
                # + type {
                m = re.match(r"\+\s+(\S+)\s*\{", stripped)
                if not m:
                    raise BrandError(f"bad component start: {stripped!r}")
                in_component = True
                current_type = m.group(1)
                current_props = {}
            elif stripped == "}":
                raise BrandError("unexpected '}'")
            elif ":" in stripped:
                key, _, val = stripped.partition(":")
                key = key.strip()
                val = val.strip()
                if val.startswith('"') and val.endswith('"'):
                    val = val[1:-1]
                globals_dict[key] = val
            else:
                raise BrandError(f"unrecognized line: {stripped!r}")

    if in_component:
        raise BrandError("unclosed component")

    return {"globals": globals_dict, "components": components}


def grub_cfg_snippet(theme_dir: str, timeout: int = 3) -> str:
    if not isinstance(timeout, int) or timeout < 0 or timeout > 60:
        raise BrandError("timeout must be int 0..60")
    if not theme_dir.startswith("/"):
        raise BrandError("theme_dir must start with /")
    if " " in theme_dir:
        raise BrandError("theme_dir must not contain spaces")

    d = theme_dir.rstrip("/")
    lines = [
        "insmod all_video",
        "insmod gfxterm",
        "insmod png",
        f"loadfont {d}/font.pf2",
        "set gfxmode=auto",
        "terminal_output gfxterm",
        f"set theme={d}/theme.txt",
        "set timeout_style=menu",
        f"set timeout={timeout}",
    ]
    return "\n".join(lines) + "\n"


def kernel_cmdline(base: str, *, quiet: bool = True, splash: bool = True) -> str:
    # Remove specific params
    remove_keys = {"quiet", "splash"}
    remove_prefixes = {"loglevel=", "vt.global_cursor_default="}

    tokens = base.split()
    seen = set()
    result = []
    for tok in tokens:
        if tok in seen:
            continue
        if tok in remove_keys:
            continue
        skip = False
        for prefix in remove_prefixes:
            if tok.startswith(prefix):
                skip = True
                break
        if skip:
            continue
        seen.add(tok)
        result.append(tok)

    if quiet:
        result.extend(["quiet", "loglevel=3", "vt.global_cursor_default=0"])
    if splash:
        result.append("splash")

    return " ".join(result)


def splash_progress(events: list[str]) -> dict:
    stages_map = {name: (pct, text) for name, pct, text in STAGES}
    max_pct = 0
    max_text = "Загрузка"
    error = False

    for ev in events:
        if error:
            break
        if ev.startswith("error:"):
            msg = ev[len("error:"):].strip()
            return {"percent": max_pct, "text": f"Ошибка: {msg}", "error": True}
        if ev in stages_map:
            pct, text = stages_map[ev]
            if pct > max_pct:
                max_pct = pct
                max_text = text

    return {"percent": max_pct, "text": max_text, "error": error}

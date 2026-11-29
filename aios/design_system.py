"""Единые токены и генераторы ресурсов веба и оболочки ИИ-ОС."""

import json
import math
import re
from copy import deepcopy
from pathlib import Path

REQUIRED_COLORS = ["bg", "surface", "surface_alt", "border", "text", "text_muted", "accent",
                   "accent_text", "danger", "warning", "success", "focus"]
THEMES: dict[str, dict[str, str]] = {
    "dark": dict(bg="#111827", surface="#1b2434", surface_alt="#253149", border="#667894",
                 text="#f3f5fa", text_muted="#aebed4", accent="#93c5fd", accent_text="#101928",
                 danger="#fca5a5", warning="#fcd34d", success="#86efac", focus="#c4b5fd"),
    "light": dict(bg="#f5f7fc", surface="#ffffff", surface_alt="#e9eef6", border="#76849b",
                  text="#142034", text_muted="#48566d", accent="#2059ae", accent_text="#ffffff",
                  danger="#b42338", warning="#8b5800", success="#166b4c", focus="#6546bf"),
}
FONTS = {"sans": ["Inter", "Cantarell", "DejaVu Sans", "sans-serif"],
         "mono": ["JetBrains Mono", "DejaVu Sans Mono", "monospace"]}
SPACING = {key: 4 * int(key) for key in ("0", "1", "2", "3", "4", "6", "8", "12", "16")}
RADII = {"sm": 6, "md": 10, "lg": 16, "full": 9999}
MOTION = {
    "duration_ms": {"fast": 120, "normal": 200, "slow": 320},
    "easing": {"standard": "cubic-bezier(0.2, 0, 0, 1)", "emphasized": "cubic-bezier(0.3, 0, 0, 1)"},
}
_PAIRS = (
    ("text", "bg", 4.5), ("text", "surface", 4.5), ("text", "surface_alt", 4.5),
    ("text_muted", "bg", 4.5), ("text_muted", "surface", 4.5), ("accent_text", "accent", 4.5),
    ("danger", "surface", 3.0), ("warning", "surface", 3.0), ("success", "surface", 3.0),
    ("accent", "bg", 3.0), ("focus", "bg", 3.0),
)
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_THEME_NAME = re.compile(r"[A-Za-z0-9_-]+")
_TYPE_KEYS = ("xs", "sm", "base", "lg", "xl", "2xl", "3xl", "4xl")


class DesignError(Exception):
    """Некорректные токены или параметры темы."""


def _check_color(color: str) -> None:
    if not isinstance(color, str) or not _COLOR.fullmatch(color):
        raise DesignError("Цвет должен иметь формат #rrggbb.")


def relative_luminance(color: str) -> float:
    _check_color(color)
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(weight * c for weight, c in zip((0.2126, 0.7152, 0.0722), linear))


def _ratio(l1: float, l2: float) -> float:
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def contrast_ratio(fg: str, bg: str) -> float:
    return round(_ratio(relative_luminance(fg), relative_luminance(bg)), 2)


def _color_roles(theme: dict) -> dict[str, str]:
    if not isinstance(theme, dict):
        raise DesignError("Тема должна содержать словарь цветовых ролей.")
    for role in REQUIRED_COLORS:
        if role not in theme:
            raise DesignError(f"В теме отсутствует цветовая роль {role}.")
        try:
            _check_color(theme[role])
        except DesignError:
            raise DesignError(f"Цвет роли {role} должен иметь формат #rrggbb.") from None
    return {role: theme[role] for role in REQUIRED_COLORS}


def check_accessibility(theme: dict) -> list[str]:
    luminances = {role: relative_luminance(color) for role, color in _color_roles(theme).items()}
    problems = []
    for fg, bg, minimum in _PAIRS:
        ratio = _ratio(luminances[fg], luminances[bg])
        # Не округляем перед проверкой порога WCAG.
        if ratio < minimum:
            problems.append(f"Недостаточный контраст {fg} на {bg}: {ratio:.2f}:1 (нужно {minimum:g}:1).")
    return problems


def _finite_number(value: object) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def type_scale(base_px: float = 16.0, ratio: float = 1.25) -> dict[str, float]:
    if not _finite_number(base_px) or base_px <= 0 or not _finite_number(ratio) or not 1.1 <= ratio <= 1.6:
        raise DesignError("Нужен положительный размер шрифта и коэффициент от 1.1 до 1.6.")
    return {key: round(base_px * ratio ** power, 2) for power, key in enumerate(_TYPE_KEYS, -2)}


def motion_for(reduced: bool) -> dict:
    motion = deepcopy(MOTION)
    if reduced:
        motion["duration_ms"] = dict.fromkeys(motion["duration_ms"], 0)
    return motion


def pick_theme(setting: str, *, system_prefers_dark: bool, hour: int | None = None) -> str:
    if setting in ("dark", "light"):
        return setting
    if setting == "auto":
        return "dark" if system_prefers_dark else "light"
    if setting == "schedule":
        if type(hour) is not int or not 0 <= hour <= 23:
            raise DesignError("Для темы по расписанию нужен целый час от 0 до 23.")
        return "light" if 7 <= hour <= 18 else "dark"
    raise DesignError("Неизвестный режим выбора темы.")


def _css_block(selector: str, variables: dict, indent: str = "") -> str:
    lines = [f"{indent}{selector} {{"]
    lines.extend(f"{indent}  --{name}: {value};" for name, value in variables.items())
    return "\n".join([*lines, f"{indent}}}"])


def _css_colors(theme: dict) -> dict:
    return {f"color-{role.replace('_', '-')}": value for role, value in _color_roles(theme).items()}


def _css_motion(reduced: bool) -> dict:
    return {f"motion-{name}": f"{ms}ms" for name, ms in motion_for(reduced)["duration_ms"].items()}


def render_css(themes: dict | None = None) -> str:
    source = THEMES if themes is None else themes
    if not isinstance(source, dict) or not {"dark", "light"} <= source.keys():
        raise DesignError("Для CSS требуются тёмная и светлая темы.")
    if any(not isinstance(name, str) or not _THEME_NAME.fullmatch(name) for name in source):
        raise DesignError("Недопустимое имя темы CSS.")
    variables = {}
    for name, faces in FONTS.items():
        variables[f"font-{name}"] = ", ".join(face if face in ("sans-serif", "monospace")
                                               else json.dumps(face, ensure_ascii=False) for face in faces)
    variables.update({f"space-{name}": f"{px}px" for name, px in SPACING.items()})
    variables.update({f"radius-{name}": f"{px}px" for name, px in RADII.items()})
    variables.update({f"text-{name}": f"{px:g}px" for name, px in type_scale().items()})
    variables.update(_css_motion(False))
    variables.update({f"ease-{name}": value for name, value in MOTION["easing"].items()})
    colors = {name: _css_colors(source[name]) for name in sorted(source)}
    default_selector = ":root:not([data-theme])"
    blocks = [_css_block(":root", variables)]
    blocks.extend(_css_block(f':root[data-theme="{name}"]', theme) for name, theme in colors.items())
    blocks.append(_css_block(default_selector, colors["dark"]))
    blocks.append("@media (prefers-color-scheme: light) {\n"
                  + _css_block(default_selector, colors["light"], "  ") + "\n}")
    blocks.append("@media (prefers-reduced-motion: reduce) {\n"
                  + _css_block(":root", _css_motion(True), "  ") + "\n}")
    return "\n\n".join(blocks) + "\n"


def render_qml(theme_name: str) -> str:
    if not isinstance(theme_name, str) or theme_name not in THEMES:
        raise DesignError("Неизвестная тема QML.")
    lines = ["pragma Singleton", "import QtQuick", "", "QtObject {"]
    for role, value in _color_roles(THEMES[theme_name]).items():
        first, *rest = role.split("_")
        name = first + "".join(part.capitalize() for part in rest)
        lines.append(f'    readonly property color {name}: "{value}"')
    for name, value in MOTION["duration_ms"].items():
        lines.append(f"    readonly property int duration{name.capitalize()}: {value}")
    for name, value in RADII.items():
        if name != "full":
            lines.append(f"    readonly property int radius{name.capitalize()}: {value}")
    for name, faces in FONTS.items():
        lines.append(f'    readonly property string font{name.capitalize()}: "{faces[0]}"')
    return "\n".join([*lines, "}", ""])


def render_theme_json() -> str:
    data = dict(themes=THEMES, fonts=FONTS, spacing=SPACING, radii=RADII,
                text_scale=type_scale(), motion=MOTION)
    return json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def write_all(outdir: str) -> list[str]:
    if not outdir or (isinstance(outdir, str) and not outdir.strip()):
        raise DesignError("Укажите каталог для ресурсов темы.")
    directory = Path(outdir)
    files = {"tokens.css": render_css(), "theme.json": render_theme_json()}
    files.update({f"theme-{name}.qml": render_qml(name) for name in ("dark", "light")})
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (directory / name).write_text(text, encoding="utf-8")
    return sorted(files)

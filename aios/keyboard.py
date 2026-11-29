"""Настройки XKB, состояние группы и исправление текста без записи на диск."""

import json

MAX_LAYOUTS = 4
XKB_MODEL = "pc105"
SUPPORTED_LAYOUTS = {
    "us": {"name": "Английская (US)", "short": "EN"},
    "ru": {"name": "Русская", "short": "RU"},
    "ua": {"name": "Украинская", "short": "UA"},
    "de": {"name": "Немецкая", "short": "DE"},
    "fr": {"name": "Французская", "short": "FR"},
    "gb": {"name": "Английская (UK)", "short": "GB"},
}
HOTKEYS = {
    "alt_shift": {"xkb": "grp:alt_shift_toggle", "combo": "Alt+Shift"},
    "ctrl_shift": {"xkb": "grp:ctrl_shift_toggle", "combo": "Ctrl+Shift"},
    "super_space": {"xkb": "grp:win_space_toggle", "combo": "Super+Space"},
}
_MODIFIERS = ("ctrl", "alt", "shift", "super")
_MODIFIER_ALIASES = {"control": "ctrl", "win": "super", "mod4": "super", "logo": "super", "meta": "super", "mod1": "alt"}
_XKB_FIELDS = ("MODEL", "LAYOUT", "VARIANT", "OPTIONS")
_US = "qwertyuiop[]asdfghjkl;'zxcvbnm,./`" 'QWERTYUIOP{}ASDFGHJKL:"ZXCVBNM<>?~'
_RU = "йцукенгшщзхъфывапролджэячсмитьбю.ё" "ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,Ё"
_TRANSLATION = {("us", "ru"): str.maketrans(_US, _RU), ("ru", "us"): str.maketrans(_RU, _US)}


class KeyboardError(Exception):
    """Недопустимая конфигурация, состояние или операция с раскладкой."""


def _supports(code) -> bool:
    return isinstance(code, str) and code in SUPPORTED_LAYOUTS


def _layout_errors(layouts) -> list[str]:
    if not isinstance(layouts, list):
        return ["Раскладки должны быть списком."]
    errors = []
    if not 1 <= len(layouts) <= MAX_LAYOUTS:
        errors.append(f"Выберите от 1 до {MAX_LAYOUTS} раскладок.")
    if any(not _supports(code) for code in layouts):
        errors.append("В списке есть недоступная раскладка.")
    codes = [code for code in layouts if isinstance(code, str)]
    if len(set(codes)) != len(codes):
        errors.append("Раскладки не должны повторяться.")
    return errors


def validate_config(cfg: dict) -> list[str]:
    if not isinstance(cfg, dict):
        return ["Конфигурация должна быть словарём."]
    errors = []
    if cfg.keys() != {"layouts", "hotkey"}:
        errors.append("Конфигурация должна содержать ровно поля layouts и hotkey.")
    if "layouts" in cfg:
        errors.extend(_layout_errors(cfg["layouts"]))
    if "hotkey" in cfg and (not isinstance(cfg["hotkey"], str) or cfg["hotkey"] not in HOTKEYS):
        errors.append("Неизвестное сочетание переключения раскладки.")
    return errors


def _check_config(cfg: dict) -> None:
    errors = validate_config(cfg)
    if errors:
        raise KeyboardError(" ".join(errors))


def xkb_env(cfg: dict) -> dict[str, str]:
    _check_config(cfg)
    layouts = cfg["layouts"]
    return {
        "XKB_DEFAULT_MODEL": XKB_MODEL,
        "XKB_DEFAULT_LAYOUT": ",".join(layouts),
        "XKB_DEFAULT_VARIANT": "," * (len(layouts) - 1),
        "XKB_DEFAULT_OPTIONS": HOTKEYS[cfg["hotkey"]]["xkb"] if len(layouts) > 1 else "",
    }


def render_labwc_environment(cfg: dict) -> str:
    return "".join(f"{key}={value}\n" for key, value in xkb_env(cfg).items())


def render_default_keyboard(cfg: dict) -> str:
    env = xkb_env(cfg)
    return "".join(f'XKB{field}="{env[f"XKB_DEFAULT_{field}"]}"\n' for field in _XKB_FIELDS) + 'BACKSPACE="guess"\n'


def console_config(cfg: dict) -> dict:
    _check_config(cfg)
    layouts = cfg["layouts"].copy()
    return dict(keymap=layouts[0], layouts=layouts, font="Cyr_a8x16" if {"ru", "ua"}.intersection(layouts) else None)


def serialize_config(cfg: dict) -> str:
    _check_config(cfg)
    return json.dumps(cfg, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def parse_config(text: str) -> dict:
    if not isinstance(text, str):
        raise KeyboardError("Настройки должны быть текстом JSON.")
    try:
        cfg = json.loads(text)
    except (ValueError, RecursionError):
        raise KeyboardError("Некорректный JSON настроек раскладки.") from None
    _check_config(cfg)
    return cfg


def render_target_files(cfg: dict) -> dict[str, str]:
    return {
        "/etc/default/keyboard": render_default_keyboard(cfg),
        "/etc/aios/labwc/environment": render_labwc_environment(cfg),
        "/etc/aios/keyboard.json": serialize_config(cfg),
    }


def default_config_for_language(lang: str) -> dict:
    if lang not in ("ru", "en"):
        raise KeyboardError("Поддерживаются языки установки ru и en.")
    return dict(layouts=["us", "ru"] if lang == "ru" else ["us"], hotkey="alt_shift")


def _check_index(index: int, count: int) -> None:
    if type(index) is not int or not 0 <= index < count:
        raise KeyboardError("Номер группы XKB вне диапазона раскладок.")


def _state_parts(state: dict) -> tuple[list, int]:
    if not isinstance(state, dict) or state.keys() != {"layouts", "index"}:
        raise KeyboardError("Некорректное состояние раскладки.")
    layouts, index = state["layouts"], state["index"]
    errors = _layout_errors(layouts)
    if errors:
        raise KeyboardError(" ".join(errors))
    _check_index(index, len(layouts))
    return layouts, index


def initial_state(cfg: dict) -> dict:
    return state_from_group(cfg, 0)


def current(state: dict) -> str:
    layouts, index = _state_parts(state)
    return layouts[index]


def cycle(state: dict, step: int = 1) -> dict:
    layouts, index = _state_parts(state)
    if type(step) is not int:
        raise KeyboardError("Шаг переключения должен быть целым числом.")
    return dict(layouts=layouts.copy(), index=(index + step) % len(layouts))


def _find_layout(layouts: list[str], code: str) -> int:
    if not _supports(code) or code not in layouts:
        raise KeyboardError("Раскладки нет в текущем списке.")
    return layouts.index(code)


def set_layout(state: dict, code: str) -> dict:
    layouts, _ = _state_parts(state)
    return dict(layouts=layouts.copy(), index=_find_layout(layouts, code))


def state_from_group(cfg: dict, group: int) -> dict:
    _check_config(cfg)
    layouts = cfg["layouts"]
    _check_index(group, len(layouts))
    return dict(layouts=layouts.copy(), index=group)


def indicator(state: dict) -> dict:
    layouts, index = _state_parts(state)
    code = layouts[index]
    layout = SUPPORTED_LAYOUTS[code]
    return dict(code=code, label=layout["short"], name=layout["name"], position=f"{index + 1}/{len(layouts)}")


def edit_layouts(cfg: dict, op: str, arg: str | None = None) -> dict:
    _check_config(cfg)
    layouts, hotkey = cfg["layouts"].copy(), cfg["hotkey"]
    if op == "add":
        layouts.append(arg)
    elif op in ("remove", "up", "down"):
        index = _find_layout(layouts, arg)
        if op == "remove":
            layouts.pop(index)
        else:
            target = index + (-1 if op == "up" else 1)
            if 0 <= target < len(layouts):
                layouts[index], layouts[target] = layouts[target], layouts[index]
    elif op == "hotkey":
        hotkey = arg
    else:
        raise KeyboardError("Неизвестное действие с раскладками.")
    edited = dict(layouts=layouts, hotkey=hotkey)
    _check_config(edited)
    return edited


def diff_config(old: dict, new: dict) -> dict:
    old_env, new_env = xkb_env(old), xkb_env(new)
    return dict(layouts_changed=old["layouts"] != new["layouts"], hotkey_changed=old["hotkey"] != new["hotkey"],
                compositor_reload=old_env != new_env, console_reload=console_config(old) != console_config(new))


def normalize_combo(combo: str) -> str:
    if not isinstance(combo, str):
        raise KeyboardError("Сочетание клавиш должно быть строкой.")
    parts = [part.strip().lower() for part in combo.split("+")]
    if not all(parts):
        raise KeyboardError("В сочетании клавиш есть пустая часть.")
    parts = [_MODIFIER_ALIASES.get(part, part) for part in parts]
    keys = [part for part in parts if part not in _MODIFIERS]
    if len(keys) > 1:
        raise KeyboardError("В сочетании допустима только одна клавиша помимо модификаторов.")
    return "+".join([mod for mod in _MODIFIERS if mod in parts] + keys)


def hotkey_conflicts(hotkey: str, shortcuts: list[str]) -> list[str]:
    if not isinstance(hotkey, str) or hotkey not in HOTKEYS:
        raise KeyboardError("Неизвестное сочетание переключения раскладки.")
    expected = normalize_combo(HOTKEYS[hotkey]["combo"])
    conflicts = []
    for combo in shortcuts:
        try:
            conflict = normalize_combo(combo) == expected
        except KeyboardError:
            continue
        if conflict:
            conflicts.append(combo)
    return conflicts


def summary_ru(cfg: dict) -> str:
    _check_config(cfg)
    layouts = cfg["layouts"]
    text = "Раскладки: " + ", ".join(SUPPORTED_LAYOUTS[code]["name"] for code in layouts)
    return text if len(layouts) == 1 else f"{text}; переключение: {HOTKEYS[cfg['hotkey']]['combo']}"


def convert_layout_text(text: str, src: str, dst: str) -> str:
    if not _supports(src) or not _supports(dst):
        raise KeyboardError("Неизвестная исходная или целевая раскладка.")
    if src == dst:
        return text
    table = _TRANSLATION.get((src, dst))
    if table is None:
        raise KeyboardError("Исправление набранного текста поддерживается только для пары us и ru.")
    return text.translate(table)

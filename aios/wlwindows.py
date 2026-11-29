"""Окна рабочего стола через wlr-foreign-toplevel: список (lswt / wlrctl) и действия (wlrctl).

Чистые функции (разбор вывода, сборка argv, поиск сокета Wayland) — без запуска процессов; запуск в aiosd_tools.
"""
from __future__ import annotations

import glob
import json
import os
import re

ACTIONS = ("focus", "close", "minimize", "maximize", "fullscreen", "unminimize", "unmaximize", "unfullscreen")


def find_wayland(sysroot: str = "/aios/sysroot") -> dict | None:
    """Сокет сессии: /run/user/<uid>/wayland-N внутри sysroot (сессия пользователя), иначе /run/aios/xdg (старый shell)."""
    cands = sorted(glob.glob(f"{sysroot}/run/user/*/wayland-[0-9]")) + sorted(glob.glob(f"{sysroot}/run/aios/xdg/wayland-[0-9]"))
    for sock in cands:
        rt = os.path.dirname(sock)
        return {"XDG_RUNTIME_DIR": rt[len(sysroot):] or "/", "WAYLAND_DISPLAY": os.path.basename(sock)}
    return None


def parse_lswt_json(text: str) -> list[dict]:
    """lswt -j (v2) печатает identifier без кавычек — чиним и разбираем."""
    fixed = re.sub(r'("identifier"\s*:\s*)([^",\s}]+)', r'\1"\2"', text)
    data = json.loads(fixed)
    out = []
    for t in data.get("toplevels", []):
        w = {"id": t.get("identifier"), "app_id": t.get("app-id") or "", "title": t.get("title") or ""}
        for k in ("activated", "minimized", "maximized", "fullscreen"):
            if k in t:
                w[k] = bool(t[k])
        out.append(w)
    return out


def parse_wlrctl_list(text: str) -> list[dict]:
    out = []
    for ln in text.splitlines():
        if ": " in ln:
            app, _, title = ln.partition(": ")
            out.append({"app_id": app.strip(), "title": title.strip()})
    return out


def render(windows: list[dict]) -> str:
    if not windows:
        return "открытых окон нет"
    lines = []
    for i, w in enumerate(windows, 1):
        flags = [k for k in ("activated", "minimized", "maximized", "fullscreen") if w.get(k)]
        lines.append(f"{i}. {w['app_id'] or '?'} — {w['title']}" + (f" [{', '.join(flags)}]" if flags else ""))
    return "\n".join(lines)


def action_argv(action: str, app_id: str = "", title: str = "") -> list[str]:
    """wlrctl toplevel <action> app_id:<id> title:<t>. Совпадение по подстроке делает aiosd по списку заранее."""
    if action not in ("focus", "close", "minimize", "maximize", "fullscreen"):
        raise ValueError(f"действие должно быть одним из: {', '.join(ACTIONS)}")
    if not app_id and not title:
        raise ValueError("нужен app_id или title окна")
    m = []
    if app_id:
        m.append(f"app_id:{app_id}")
    if title:
        m.append(f"title:{title}")
    return ["wlrctl", "toplevel", action, *m]


# wlrctl умеет только ставить состояния; снять — через клавиши labwc (rc.xml из setup.py) после фокуса окна
_UNSET_KEYS = {"unfullscreen": "F11", "unmaximize": "Up"}


def action_plan(action: str, app_id: str = "", title: str = "") -> list[list[str]]:
    """Список команд для действия: unminimize = фокус; unfullscreen/unmaximize = фокус + Super+F11 / Super+Up."""
    if action == "unminimize":
        return [action_argv("focus", app_id, title)]
    if action in _UNSET_KEYS:
        return [action_argv("focus", app_id, title),
                ["wtype", "-M", "logo", "-k", _UNSET_KEYS[action], "-m", "logo"]]
    return [action_argv(action, app_id, title)]


def pick(windows: list[dict], query: str) -> dict | None:
    """Окно по запросу: точный app_id, затем подстрока app_id/title без учёта регистра."""
    q = (query or "").strip().lower()
    if not q:
        return None
    for w in windows:
        if w["app_id"].lower() == q:
            return w
    for w in windows:
        if q in w["app_id"].lower() or q in w["title"].lower():
            return w
    return None


# --- клавиши для wtype (gui_input action=key) -------------------------------------------------------------
MODS = {"super": "logo", "win": "logo", "windows": "logo", "meta": "logo", "logo": "logo", "cmd": "logo", "mod4": "logo",
        "ctrl": "ctrl", "control": "ctrl", "ctl": "ctrl", "strg": "ctrl", "alt": "alt", "mod1": "alt", "option": "alt",
        "shift": "shift", "altgr": "altgr", "капс": "capslock", "capslock": "capslock"}
# одиночное нажатие модификатора — это клавиша (Super отдельно открывает меню «Пуск»)
MOD_KEYSYM = {"logo": "Super_L", "ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "altgr": "ISO_Level3_Shift",
              "capslock": "Caps_Lock"}
KEYS = {"enter": "Return", "return": "Return", "ввод": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab",
        "space": "space", "пробел": "space", "backspace": "BackSpace", "bksp": "BackSpace", "del": "Delete",
        "delete": "Delete", "ins": "Insert", "insert": "Insert", "home": "Home", "end": "End",
        "pageup": "Prior", "pgup": "Prior", "pagedown": "Next", "pgdn": "Next", "up": "Up", "down": "Down",
        "left": "Left", "right": "Right", "print": "Print", "printscreen": "Print", "prtsc": "Print",
        "menu": "Menu", "plus": "plus", "minus": "minus", "comma": "comma", "period": "period", "slash": "slash"}


def key_argv(combo: str) -> list[str]:
    """«SUPER», «Super+E», «ctrl+alt+t», «Win», «F4», «Enter» → argv wtype (модификаторы через -M/-m)."""
    parts = [p.strip() for p in re.split(r"\s*\+\s*", (combo or "").strip()) if p.strip()]
    if not parts:
        raise ValueError("пустая клавиша")
    mods, key = [], None
    for i, p in enumerate(parts):
        low = p.lower()
        if low in MODS:
            if i == len(parts) - 1:  # модификатор последним — нажать его как клавишу (Super, Super+Shift)
                key = MOD_KEYSYM[MODS[low]]
                break
            mods.append(MODS[low])
            continue
        if i != len(parts) - 1:
            raise ValueError(f"неизвестный модификатор «{p}»")
        if re.fullmatch(r"[fF]([1-9]|1[0-9]|2[0-4])", p):
            key = p.upper()
        elif low in KEYS:
            key = KEYS[low]
        elif len(p) == 1:
            key = p.lower() if mods else p
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", p):
            key = p  # имя keysym как есть: XF86AudioMute, KP_Enter
        else:
            raise ValueError(f"неизвестная клавиша «{p}»")
    argv = ["wtype"]
    for m in mods:
        argv += ["-M", m]
    argv += ["-k", key]
    for m in reversed(mods):
        argv += ["-m", m]
    return argv

"""
Графический live-режим ISO ИИ-ОС: параметры загрузки, решение о GUI/toram,
overlay, пользователь, иконки, пункты GRUB. Только стандартная библиотека.
"""

import re

ISO_SQFS = "/run/aios/iso/sysroot.sqfs"
RAM_SQFS = "/run/aios/sysroot.sqfs"
RO = "/run/aios/ro"
RW = "/run/aios/rw"
TARGET = "/aios/sysroot"
MIN_GUI_RAM_MB = 1536
BASE_ICONS = ["aios-chat", "files", "terminal", "text-editor", "settings", "home", "computer"]

_PERSIST_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
_LABEL_RE = re.compile(r"^[A-Z0-9_]{1,32}$")


class LiveError(Exception):
    pass


def parse_cmdline(text: str) -> dict:
    result = {}
    for token in text.split():
        if "=" in token:
            key, _, val = token.partition("=")
            result[key] = val
        else:
            result[token] = True
    return result


def live_mode(cmd: dict, *, ram_mb: int, iso_mb: int, installed: bool) -> dict:
    is_live = "aios.live" in cmd or not installed

    reasons = []

    # GUI logic
    gui_val = cmd.get("aios.gui")
    if gui_val == "0":
        gui = False
        reasons.append("gui выключен параметром")
    elif gui_val == "1":
        gui = True
        reasons.append("gui включён параметром")
    elif gui_val is None:
        if ram_mb >= MIN_GUI_RAM_MB:
            gui = True
        else:
            gui = False
            reasons.append("мало памяти для рабочего стола")
    else:
        raise LiveError(f"invalid aios.gui value: {gui_val}")

    # toram logic
    toram = False
    if is_live and "aios.toram" in cmd:
        if ram_mb >= iso_mb + 2048:
            toram = True
        else:
            reasons.append("мало памяти для toram")

    # persist logic
    persist = None
    if is_live and "aios.persist" in cmd:
        persist_val = cmd["aios.persist"]
        if isinstance(persist_val, str) and not _PERSIST_RE.match(persist_val):
            raise LiveError(f"invalid persist label: {persist_val}")
        persist = persist_val

    return {
        "live": is_live,
        "gui": gui,
        "toram": toram,
        "persist": persist,
        "reasons": reasons,
    }


def overlay_commands(*, persist: str | None, toram: bool) -> list[str]:
    if persist is not None and not _PERSIST_RE.match(persist):
        raise LiveError(f"invalid persist label: {persist}")

    cmds = []

    if toram:
        cmds.append(f"cp {ISO_SQFS} {RAM_SQFS}")
        sqfs_source = RAM_SQFS
    else:
        sqfs_source = ISO_SQFS

    cmds.append(f"mkdir -p {RO} {RW} {TARGET}")
    cmds.append(f"mount -t squashfs -o loop,ro {sqfs_source} {RO}")

    if persist is None:
        cmds.append(f"mount -t tmpfs -o size=50%,mode=0755 tmpfs {RW}")
    else:
        cmds.append(f"mount -L {persist} {RW}")

    cmds.append(f"mkdir -p {RW}/upper {RW}/work")
    cmds.append(f"mount -t overlay overlay -o lowerdir={RO},upperdir={RW}/upper,workdir={RW}/work {TARGET}")

    return cmds


def live_user(lang: str = "ru") -> dict:
    if lang == "ru":
        return {
            "user": "aios",
            "uid": 1000,
            "home": "/home/aios",
            "groups": ["wheel", "video", "audio", "input"],
            "autologin": True,
            "locale": "ru_RU.UTF-8",
            "keyboard": ["us", "ru"],
        }
    elif lang == "en":
        return {
            "user": "aios",
            "uid": 1000,
            "home": "/home/aios",
            "groups": ["wheel", "video", "audio", "input"],
            "autologin": True,
            "locale": "en_US.UTF-8",
            "keyboard": ["us"],
        }
    else:
        raise LiveError(f"unsupported lang: {lang}")


def desktop_icons(live: bool) -> list[str]:
    result = list(BASE_ICONS)
    if live:
        result.insert(0, "aios-install")
    return result


def grub_entries(iso_label: str) -> list[tuple[str, str]]:
    if not _LABEL_RE.match(iso_label):
        raise LiveError(f"invalid ISO label: {iso_label}")

    prefix = f"aios.iso=LABEL={iso_label}"
    return [
        ("ИИ-ОС — рабочий стол (live)", f"{prefix} aios.live quiet splash"),
        ("ИИ-ОС — live в памяти (toram)", f"{prefix} aios.live aios.toram quiet splash"),
        ("ИИ-ОС — текстовый режим", f"{prefix} aios.live aios.gui=0"),
        ("Установить ИИ-ОС", f"{prefix} aios.install quiet splash"),
    ]

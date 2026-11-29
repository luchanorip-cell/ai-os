"""Политика подтверждений ИИ-ОС: спрашивать только про глобальные вещи.

Уровни: careful («Осторожно» — всё, что меняет систему), normal («Обычный», по умолчанию), minimal («Минимум»).
Без подтверждения (normal): чтение и сведения о системе, открытие файлов/программ (app_launch), раскладка/язык/модель,
создание и правка файлов в домашней папке, установка обычных приложений (снапшот автоматически).
С подтверждением: удаление, изменения вне /home, удаление пакетов, обновление системы, ядро/загрузчик/драйверы,
пакеты с системными службами или тяжёлые (≳200 МБ), перезагрузка/выключение, сеть, диски, службы, прочий root.
"""
from __future__ import annotations

import posixpath
import re

LEVELS = ("careful", "normal", "minimal")
DEFAULT = "normal"
LABELS = {"ru": {"careful": "Осторожно", "normal": "Обычный", "minimal": "Минимум"},
          "en": {"careful": "Careful", "normal": "Normal", "minimal": "Minimal"}}
HOME_PREFIXES = ("/home/", "/root/", "/tmp/")
HEAVY_MB = 200
# ядро, загрузчик, драйверы/прошивки, init и системные службы
SYSTEM_PKG = re.compile(r"^(linux-|grub|syslinux|systemd-boot|efibootmgr|mkinitfs|.*-firmware$|firmware-|mesa-dri|"
                        r"xf86-video-|nvidia|.*-openrc$|openrc|busybox|musl|apk-tools|alpine-base|eudev|udev|dbus$|"
                        r"networkmanager|wpa_supplicant|openssh-server|openssh$|dropbear|docker|podman|containerd|"
                        r"nginx|apache2|postgresql|mariadb|samba|cups|seatd|elogind|pipewire$|sudo|doas)",
                        re.IGNORECASE)
# оболочка только на чтение: сведения о системе без подтверждения (normal/minimal)
_READONLY_CMD = re.compile(r"^(ls|cat|head|tail|df|du|free|uname|uptime|whoami|id|ps|top -bn1|lsblk|blkid|ip (a|addr|r|route|link)"
                           r"|ifconfig|hostname|date|env|printenv|mount|findmnt|lscpu|lspci|lsusb|lsmod|dmesg|wc|stat|file"
                           r"|which|type|apk (info|search|list|policy)|echo|pwd|grep|find|sort|uniq|cut|tr)(\s|$)")
_SHELL_META = re.compile(r"[;&|`$<>]|\b(rm|mv|cp|dd|mkfs|chmod|chown|kill|reboot|poweroff|halt|shutdown)\b")


def label(level: str, lang: str = "ru") -> str:
    return LABELS.get(lang, LABELS["ru"]).get(level, level)


def normalize(level: object) -> str:
    return level if level in LEVELS else DEFAULT


def readonly_shell(cmd: str) -> bool:
    c = (cmd or "").strip()
    return bool(c) and bool(_READONLY_CMD.match(c)) and not _SHELL_META.search(c.replace(" | grep ", " ").replace("2>/dev/null", ""))


def _in_home(path: object) -> bool:
    if not isinstance(path, str) or not path.startswith("/"):
        return False
    p = posixpath.normpath(path)
    return any(p.startswith(h) or p + "/" == h for h in HOME_PREFIXES)


def system_packages(pkgs: list[str]) -> list[str]:
    return [p for p in pkgs if isinstance(p, str) and SYSTEM_PKG.match(p)]


# саморазвитие: правка в песочнице — без вопросов; применение к системе и откат — глобальные действия
SELF_SANDBOX = ("self_improve_propose", "self_improve_list")
SELF_GLOBAL = ("self_improve_apply", "self_improve_rollback")


def decide(name: str, args: dict | None, level: str = DEFAULT, *, risk: str = "moderate",
           pkg_estimate_mb: float | None = None, owner: bool = False) -> dict:
    """{"confirm": bool, "snapshot": bool, "reason": str} для вызова инструмента name(args) на уровне level.
    owner=True — ход в активном режиме владельца (кодовое слово проверено aios.owner): приказ владельца —
    высший приоритет и сам подтверждает глобальные действия (снапшот перед изменением остаётся)."""
    a = args if isinstance(args, dict) else {}
    level = normalize(level)
    if risk == "safe":
        return dict(confirm=False, snapshot=False, reason="чтение/сведения")
    if owner:
        return dict(confirm=False, snapshot=True, reason="подтверждено владельцем (кодовое слово)")
    if name in SELF_SANDBOX:
        return dict(confirm=False, snapshot=False, reason="саморазвитие: правка в песочнице, система не меняется")
    if name in SELF_GLOBAL:
        return dict(confirm=True, snapshot=True, reason="саморазвитие: изменение работающей системы")
    if name == "app_launch" and level != "careful":
        # открыть программу/файл в сеансе пользователя: система не меняется, снапшот не нужен
        return dict(confirm=False, snapshot=False, reason="открытие программы")
    if level == "careful":
        return dict(confirm=True, snapshot=True, reason="уровень «Осторожно»: подтверждаются все изменения")

    def yes(reason, snap=True):
        return dict(confirm=True, snapshot=snap, reason=reason)

    def no(reason, snap=False):
        return dict(confirm=False, snapshot=snap, reason=reason)

    if name == "files_write":
        return no("файл в домашней папке") if _in_home(a.get("path")) else yes("изменение вне /home")
    if name == "files_delete":
        if level == "minimal" and _in_home(a.get("path")):
            return no("удаление в домашней папке (уровень «Минимум»)", snap=True)
        return yes("удаление")
    if name == "pkg_install":
        pkgs = a.get("packages") or a.get("names") or []
        sysp = system_packages(pkgs)
        if sysp:
            return yes("системные пакеты (ядро/загрузчик/драйверы/службы): " + ", ".join(sysp))
        if pkg_estimate_mb is not None and pkg_estimate_mb > HEAVY_MB:
            return yes(f"много зависимостей (~{pkg_estimate_mb:.0f} МБ > {HEAVY_MB} МБ)")
        return no("обычное приложение из репозитория; снапшот автоматически", snap=True)
    if name in ("pkg_remove", "pkg_upgrade", "system_upgrade", "snapshot_rollback", "net_configure",
                "service_restart", "disk_partition", "disk_format", "power"):
        return yes({"pkg_remove": "удаление пакетов", "snapshot_rollback": "откат системы", "net_configure": "сеть",
                    "service_restart": "системная служба"}.get(name, "глобальное изменение"))
    if name == "process_kill":
        return no("завершение процесса (уровень «Минимум»)") if level == "minimal" else yes("сигнал процессу от root")
    if name == "settings_set":
        key = str(a.get("key", ""))
        if key.split(".")[0] in ("ui", "keyboard", "layout", "lang", "model", "appearance", "wallpaper", "theme"):
            return no("раскладка/язык/модель/оформление")
        return yes("системная настройка")
    if name == "memory_save":
        return no("запись в память ассистента")
    if name in ("gui_input", "gui_window_action"):
        return no("ввод в окно пользователя")
    if name == "shell":
        if readonly_shell(str(a.get("cmd", ""))):
            return no("команда только на чтение")
        return yes("произвольная команда от root")
    return yes("изменение системы") if risk == "dangerous" else no("пользовательское действие", snap=True)


def describe(level: str, lang: str = "ru") -> str:
    level = normalize(level)
    if lang == "en":
        base = {"careful": "Careful: every change asks for confirmation.",
                "normal": "Normal: no confirmation for reading, opening files/apps, layout/language/model, editing files "
                          "in the home folder and installing regular apps (auto snapshot). Confirmation for deleting, "
                          "changes outside /home, removing packages, system/kernel/bootloader/driver updates, packages "
                          "with system services or >200 MB, reboot/power, network, disks, services, other root commands.",
                "minimal": "Minimal: like Normal, but deleting in the home folder and stopping processes do not ask."}
        return f"Confirmation level: {base[level]}"
    base = {"careful": "«Осторожно»: подтверждается любое изменение системы.",
            "normal": "«Обычный»: без подтверждения — чтение и сведения о системе, открытие файлов и программ, раскладка, "
                      "язык и модель, создание и правка файлов в домашней папке, установка обычных приложений "
                      "(снапшот автоматически). С подтверждением — удаление, изменения вне /home, удаление пакетов, "
                      "обновление системы, ядра, загрузчика и драйверов, пакеты со службами или тяжелее 200 МБ, "
                      "перезагрузка и выключение, сеть, диски, службы, прочие команды от root.",
            "minimal": "«Минимум»: как «Обычный», но удаление в домашней папке и завершение процессов без вопросов."}
    return f"Уровень подтверждений {base[level]}"

#!/usr/bin/python3
"""Смена языка всего рабочего стола без перезагрузки (вызывает aiosd после /api/lang).

Выполняется от root внутри chroot /aios/sysroot: langswitch.py --lang ru|en
1. setup.py --lang перегенерирует конфиги пользователя (lxqt.conf language, панель, меню labwc, locale.env);
2. окружение берётся у работающего labwc пользователя (WAYLAND_DISPLAY, DBUS_SESSION_BUS_ADDRESS, …), язык заменяется;
3. labwc получает SIGHUP (перечитать rc.xml и menu.xml), оболочка LXQt — панель, рабочий стол pcmanfm-qt,
   уведомления — перезапускается с новым LANG/LC_ALL/LANGUAGE. Окно чата не трогается: оно меняет язык само.
Файлы пользователя не удаляются; уже открытые сторонние программы сменят язык после повторного запуска.
"""
import argparse
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, "/usr/lib/aios-desktop")
import i18n  # noqa: E402

# что перезапускать: (аргументы pkill, команда запуска); окна на Python ищутся по пути скрипта (-f)
SHELL_PARTS = [
    ("-x lxqt-panel", "lxqt-panel >/tmp/aios-panel-$USER.log 2>&1"),
    ("-x pcmanfm-qt", "pcmanfm-qt --desktop --profile=lxqt >/tmp/aios-desktop-$USER.log 2>&1"),
    ("-x lxqt-notificationd", "lxqt-notificationd >/dev/null 2>&1"),
    ("-x lxqt-runner", None),  # запускается по требованию (W-r) — только завершить
    ("-f /usr/lib/aios-desktop/askbar.py", "aios-askbar >/tmp/aios-askbar-$USER.log 2>&1"),  # строка ввода
    ("-f /usr/lib/aios-desktop/startmenu.py", None),  # меню «Пуск» откроется заново уже на новом языке
]
KEEP = ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "HOME", "USER", "LOGNAME", "PATH",
        "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION", "XDG_MENU_PREFIX",
        "QT_QPA_PLATFORM", "QT_QPA_PLATFORMTHEME", "QT_QUICK_BACKEND", "QT_WAYLAND_DISABLE_WINDOWDECORATION",
        "GDK_BACKEND", "XCURSOR_THEME", "XCURSOR_SIZE", "LABWC_PID", "LABWC_VER", "XKB_DEFAULT_LAYOUT",
        "XKB_DEFAULT_OPTIONS", "XKB_DEFAULT_MODEL", "XKB_DEFAULT_VARIANT", "SHELL", "DISPLAY", "XAUTHORITY")


def parse_environ(raw: bytes) -> dict:
    out = {}
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            out[k.decode(errors="replace")] = v.decode(errors="replace")
    return out


def session_env(environ: dict, lang: str) -> dict:
    """Окружение для перезапуска оболочки: нужное из окружения labwc + новая локаль."""
    env = {k: v for k, v in environ.items() if k in KEEP or k.startswith("XKB_")}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin")
    env.update(i18n.locale_env(lang))
    return env


def restart_script(env: dict) -> str:
    """sh-скрипт от имени пользователя: завершить части оболочки и запустить их заново с новым окружением."""
    q = lambda s: "'" + s.replace("'", "'\\''") + "'"  # noqa: E731
    lines = ["".join(f"export {k}={q(v)}\n" for k, v in sorted(env.items()))]
    for match, _ in SHELL_PARTS:
        lines.append(f"pkill -u \"$(id -u)\" {match} 2>/dev/null\n")
    lines.append("sleep 0.5\n")
    for _, cmd in SHELL_PARTS:
        if cmd:
            lines.append(f"setsid sh -c {q(cmd)} </dev/null &\n")
    return "".join(lines)


def xwayland_display(uid: int, proc: str = "/proc") -> str:
    """DISPLAY сеанса: labwc выставляет его себе через setenv, в /proc/<labwc>/environ его нет;
    берём из командной строки Xwayland («Xwayland :1 …»). Без него перезапущенные панель и рабочий стол
    передают программам пустой DISPLAY и X11-программы (LibreOffice) не открываются."""
    for pid in (p for p in os.listdir(proc) if p.isdigit()):
        try:
            if open(f"{proc}/{pid}/comm").read().strip() != "Xwayland" or os.stat(f"{proc}/{pid}").st_uid != uid:
                continue
            for tok in open(f"{proc}/{pid}/cmdline", "rb").read().decode(errors="replace").split("\0"):
                if tok[:1] == ":" and tok[1:].isdigit():
                    return tok
        except OSError:
            continue
    return ""


def socket_display(pid: int, proc: str = "/proc") -> str:
    """DISPLAY по X11-сокету, который слушает labwc (Xwayland у labwc ленивый и до первого X-клиента не запущен)."""
    import re
    try:
        inodes = {}
        for ln in open(f"{proc}/{pid}/net/unix").read().splitlines()[1:]:
            f = ln.split()
            m = re.search(r"/tmp/\.X11-unix/X(\d+)$", f[7]) if len(f) >= 8 else None
            if m:
                inodes[f[6]] = ":" + m.group(1)
        for fd in os.listdir(f"{proc}/{pid}/fd"):
            try:
                m = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(f"{proc}/{pid}/fd/{fd}"))
            except OSError:
                continue
            if m and m.group(1) in inodes:
                return inodes[m.group(1)]
    except OSError:
        pass
    return ""


def find_labwc(uid: int, proc: str = "/proc"):
    for pid in sorted((p for p in os.listdir(proc) if p.isdigit()), key=int):
        try:
            if open(f"{proc}/{pid}/comm").read().strip() != "labwc" or os.stat(f"{proc}/{pid}").st_uid != uid:
                continue
            return int(pid), parse_environ(open(f"{proc}/{pid}/environ", "rb").read())
        except OSError:
            continue
    return None, {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", required=True)
    ap.add_argument("--no-restart", action="store_true")
    a = ap.parse_args()
    lang = i18n.norm(a.lang)
    try:
        user, home = open("/run/aios/session-user").read().strip().split(":", 1)
    except (OSError, ValueError):
        print("нет сеанса рабочего стола", file=sys.stderr)
        return 1
    import pwd
    pw = pwd.getpwnam(user)
    subprocess.run([sys.executable, "/usr/lib/aios-desktop/setup.py", "--user", user, "--home", home, "--lang", lang],
                   check=False)
    if a.no_restart:
        return 0
    pid, environ = find_labwc(pw.pw_uid)
    if not pid:
        print("labwc не найден — язык применится при следующем входе", file=sys.stderr)
        return 0
    os.kill(pid, signal.SIGHUP)  # labwc --reconfigure: rc.xml, menu.xml
    disp = environ.get("DISPLAY") or xwayland_display(pw.pw_uid) or socket_display(pid)
    if disp:
        environ = dict(environ, DISPLAY=disp)
    script = restart_script(session_env(environ, lang))
    subprocess.run(["su", "-s", "/bin/sh", user, "-c", script], check=False, timeout=30)
    time.sleep(0.5)
    print(f"язык рабочего стола: {lang}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/python3
"""Вход в служебную консоль ИИ-ОС (tty2): пароль пользователя из группы wheel установленной системы.

После успешного входа — root-оболочка хоста (initramfs). Пароль сверяется с SHA-512 crypt
из /aios/sysroot/etc/shadow (его пишет установщик). Если система не установлена
(live/установка) — пользователей нет, и консоль открывается как в любом live-образе.
"""
from __future__ import annotations

import getpass
import hmac
import os
import re
import sys
import time

sys.path.insert(0, "/usr/lib/aios/modules")
from aios.install_config import sha512_crypt  # noqa: E402

ROOT = os.environ.get("AIOS_SYSROOT", "/aios/sysroot")
HASH = re.compile(r"^\$6\$(?:rounds=(\d+)\$)?([./0-9A-Za-z]{1,16})\$[./0-9A-Za-z]{86}$")


def read(path: str) -> list[list[str]]:
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            return [ln.rstrip("\n").split(":") for ln in f if ":" in ln]
    except OSError:
        return []


def admins() -> dict[str, str]:
    """Имя -> хеш для пользователей группы wheel с SHA-512 паролем."""
    wheel = set()
    for g in read("etc/group"):
        if g[0] == "wheel" and len(g) > 3:
            wheel = {u for u in g[3].split(",") if u}
    return {s[0]: s[1] for s in read("etc/shadow") if s[0] in wheel and len(s) > 1 and HASH.match(s[1])}


def check(hashed: str, password: str) -> bool:
    m = HASH.match(hashed)
    if not m:
        return False
    try:
        calc = sha512_crypt(password, m.group(2), int(m.group(1) or 5000))
    except Exception:
        return False
    return hmac.compare_digest(calc.encode(), hashed.encode())


def shell(user: str | None) -> None:
    os.environ.update(HOME="/root", AIOS_CONSOLE_USER=user or "live", PS1="aios-host# ")
    os.chdir("/root")
    os.execv("/bin/sh", ["-sh"])


def check_once(users: dict[str, str]) -> int:
    """--check: одна попытка входа (для /sh и !команд текстового чата tty1). 0 — пароль верный."""
    if not users:
        return 0
    try:
        user = input("Логин администратора: ").strip()
        password = getpass.getpass("Пароль: ")
    except (EOFError, KeyboardInterrupt):
        print()
        return 1
    ok = user in users and check(users[user], password)
    with open("/run/aios/console-login.log", "a") as f:
        f.write(f"{time.strftime('%F %T')} tty1-chat {'ok' if ok else 'fail'} {user[:32]!r}\n")
    if not ok:
        time.sleep(2)
        print("Неверный логин или пароль.")
    return 0 if ok else 1


def main() -> int:
    users = admins()
    if "--check" in sys.argv:
        return check_once(users)
    if not users:
        print("\nИИ-ОС: служебная консоль (система не установлена — вход без пароля)\n")
        shell(None)
    host = open("/etc/hostname").read().strip() if os.path.exists("/etc/hostname") else "aios"
    print(f"\n\033[1mИИ-ОС — служебная консоль {host}\033[0m\nВход: администратор (пароль, заданный при установке). Alt+F1 — рабочий стол.\n")
    fails = 0
    while True:
        try:
            user = input("Логин: ").strip()
            password = getpass.getpass("Пароль: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if user in users and check(users[user], password):
            print(f"Добро пожаловать, {user}. Это root-оболочка хоста — будьте аккуратны.\n")
            with open("/run/aios/console-login.log", "a") as f:
                f.write(f"{time.strftime('%F %T')} tty2 ok {user}\n")
            shell(user)
        fails += 1
        with open("/run/aios/console-login.log", "a") as f:
            f.write(f"{time.strftime('%F %T')} tty2 fail {user[:32]!r}\n")
        print("Неверный логин или пароль.\n")
        time.sleep(min(30, 2 * fails))


if __name__ == "__main__":
    sys.exit(main())

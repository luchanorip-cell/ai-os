"""
048: live-режим с рабочим столом — команды для /init. Логика решений — aios.live_gui.
    python3 -m aios.live_boot shell [--cmdline FILE] [--ram-mb N] [--iso-mb N] [--root PREFIX]
печатает строки sh: переменные LIVE_GUI/LIVE_TORAM/LIVE_PERSIST и команды монтирования
sysroot.sqfs (с ISO) как overlay в /aios/sysroot; --root — префикс путей (проверка на сборочной машине).
"""
from __future__ import annotations

import argparse
import os
import re
import shlex

from aios import live_gui as lg

PATHS = (lg.ISO_SQFS, lg.RAM_SQFS, lg.RO, lg.RW, lg.TARGET)


def _mem_mb() -> int:
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemTotal:"):
                return int(ln.split()[1]) // 1024
    except OSError:
        pass
    return 0


def prefixed(cmd: str, root: str) -> str:
    if not root:
        return cmd
    rx = re.compile("|".join(re.escape(p) for p in sorted(PATHS, key=len, reverse=True)))
    return rx.sub(lambda m: root.rstrip("/") + m.group(0), cmd)


def user_commands(lang: str, target: str = lg.TARGET) -> list[str]:
    """Пользователь live-сеанса без пароля. До bind-монтирования /dev в chroot нет /dev/null — перенаправления
    снаружи chroot; uid из live_user, если свободен, иначе первый свободный (adduser без -u)."""
    u = lg.live_user(lang)
    q = shlex.quote
    groups = " ".join(u["groups"])
    add = (f"id -u {u['user']} || {{ grep -q '^[^:]*:[^:]*:{u['uid']}:' /etc/passwd && "
           f"adduser -D -h {u['home']} -s /bin/sh {u['user']} || "
           f"adduser -D -u {u['uid']} -h {u['home']} -s /bin/sh {u['user']}; }}")
    return [f"chroot {target} sh -c {q(add)} >/dev/null 2>&1",
            f"chroot {target} sh -c {q(f'for g in {groups}; do addgroup {u['user']} $g; done; true')} >/dev/null 2>&1",
            f"chroot {target} passwd -d {u['user']} >/dev/null 2>&1 || true",
            f"chroot {target} id -u {u['user']} >/dev/null 2>&1"]


def shell(cmdline: str, *, ram_mb: int, iso_mb: int, root: str = "", lang: str = "ru",
          sqfs_exists: bool | None = None) -> str:
    mode = lg.live_mode(lg.parse_cmdline(cmdline), ram_mb=ram_mb, iso_mb=iso_mb, installed=False)
    if sqfs_exists is None:
        sqfs_exists = os.path.exists(prefixed(lg.ISO_SQFS, root))
    out = [f"LIVE_GUI={1 if mode['gui'] and sqfs_exists else 0}", f"LIVE_TORAM={1 if mode['toram'] else 0}",
           f"LIVE_PERSIST={shlex.quote(mode['persist'] or '')}",
           f"LIVE_REASON={shlex.quote('; '.join(mode['reasons']) or ('' if sqfs_exists else 'нет sysroot.sqfs на ISO'))}"]
    if mode["gui"] and sqfs_exists:
        cmds = [prefixed(c, root) for c in lg.overlay_commands(persist=mode["persist"], toram=mode["toram"])]
        cmds += [prefixed(c, root) for c in user_commands(lang)]
        out.append("live_mount() {\n" + "\n".join(f"  {c} || return 1" for c in cmds) + "\n}")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="aios.live_boot")
    ap.add_argument("cmd", choices=["shell"])
    ap.add_argument("--cmdline", default="/proc/cmdline")
    ap.add_argument("--ram-mb", type=int, default=None)
    ap.add_argument("--iso-mb", type=int, default=None)
    ap.add_argument("--root", default="")
    ap.add_argument("--lang", default="ru")
    a = ap.parse_args(argv)
    text = open(a.cmdline).read()
    sq = prefixed(lg.ISO_SQFS, a.root)
    iso_mb = a.iso_mb if a.iso_mb is not None else (os.path.getsize(sq) >> 20 if os.path.exists(sq) else 0)
    print(shell(text, ram_mb=a.ram_mb if a.ram_mb is not None else _mem_mb(), iso_mb=iso_mb, root=a.root,
                lang=a.lang), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

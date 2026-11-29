#!/usr/bin/python3
"""Чат ИИ-ОС для локальной консоли: tty1 или окно Wayland-киоска (cage + foot).

Говорит с aiosd по http://127.0.0.1:9080 (локальным клиентам токен не нужен).
Команды aiosd (/model, /status, /confirm, /snapshot, /pkg, /update) уходят демону, плюс локальные:
  !команда выполнить в оболочке (локальная консоль = root; снапшот и журнал)
  /sh оболочка busybox (exit — назад)
  /token показать токен веб-чата первой загрузки; /token hide — больше не показывать
  /panel панель статуса; /help — справка
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = "http://127.0.0.1:9080"
SHOW = ["/aios/etc/webchat.token.show", "/run/aios/webchat.token.show"]
C = {"b": "\033[1;34m", "g": "\033[1;32m", "y": "\033[1;33m", "c": "\033[1;36m", "d": "\033[2m", "0": "\033[0m"}



_ADMIN_UNTIL = 0.0


def admin_ok() -> bool:
    """Пароль администратора для /sh и !команд (root-оболочка хоста); помнится 10 минут."""
    global _ADMIN_UNTIL
    if time.time() < _ADMIN_UNTIL:
        return True
    if subprocess.call(["/usr/bin/python3", "/usr/lib/aios/aios-console-login.py", "--check"]) == 0:
        _ADMIN_UNTIL = time.time() + 600
        return True
    return False


def call(path, obj=None, timeout=900):
    data = None if obj is None else json.dumps(obj).encode()
    req = urllib.request.Request(API + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def token_notice():
    for p in SHOW:
        if os.path.exists(p):
            return p, open(p).read().strip()
    return None, None


def banner():
    print(f"\n{C['c']}  ИИ-ОС — чат управления системой{C['0']}   (/help — команды)\n")
    panel = call("/api/panel", timeout=5)
    print(panel if isinstance(panel, str) else "")
    s = call("/api/status", timeout=5)
    if isinstance(s, dict):
        print(f"  IP: {', '.join(s['ip']) or 'нет'} · веб-чат http://<IP>:9080/ · движок {s['engine_backend']}"
              f" · GUI: {s['gui'].get('state')} · обновления: {s['update'].get('state')}")
        if s["install_job"].get("state") in ("running", "verifying"):
            j = s["install_job"]
            print(f"  {C['y']}идёт установка модели {j.get('file')}: {j.get('bytes_done', 0) >> 20} / "
                  f"{j.get('bytes_total', 0) >> 20} МиБ{C['0']}")
    p, t = token_notice()
    if t:
        print(f"\n{C['y']}{t}{C['0']}\n  (/token hide — убрать показ с экрана)")
    print()


def main():
    os.environ.setdefault("TERM", "linux")
    for _ in range(90):
        try:
            call("/api/status", timeout=2)
            break
        except Exception:
            time.sleep(1)
    banner()
    while True:
        try:
            line = input(f"{C['b']}вы>{C['0']} ").strip()
        except EOFError:
            time.sleep(1)
            continue
        except KeyboardInterrupt:
            print()
            continue
        if not line:
            continue
        try:
            if line in ("/help", "/помощь"):
                print(__doc__)
                print(call("/chat", {"message": "/help"}).get("reply"))
            elif line in ("/panel", "/панель"):
                print(call("/api/panel"))
            elif line.startswith("/token"):
                p, t = token_notice()
                if "hide" in line and p:
                    os.remove(p)
                    print("  Показ токена отключён (сам токен действует; хэш в /aios/etc/webchat.token).")
                else:
                    print(t or "  Токен больше не показывается (удалён показ). Новый: удалите /aios/etc/webchat.token и перезагрузите.")
            elif (line == "/sh" or line.startswith("!")) and not admin_ok():
                print("  Нужен пароль администратора (того, что задан при установке).")
            elif line == "/sh":
                subprocess.call(["/bin/sh", "-l"])
            elif line.startswith("!"):
                snap = call("/api/snapshot", {"reason": "console-shell"})
                print(f"  {C['d']}(снапшот: {snap.get('name') or snap.get('error')}){C['0']}")
                subprocess.call(line[1:], shell=True)
            else:
                t0 = time.time()
                print(f"  {C['d']}…думаю{C['0']}", end="\r")
                r = call("/chat", {"message": line})
                if not isinstance(r, dict):
                    print(r)
                    continue
                for c in r.get("tool_calls", []):
                    tag = f" [снапшот {c['snapshot']}]" if c.get("snapshot") else ""
                    tag += f" [ждёт /confirm {c['pending']}]" if c.get("pending") else ""
                    print(f"  {C['d']}⚙ {c['tool']} {json.dumps(c['args'], ensure_ascii=False)}{tag}{C['0']}")
                if r.get("thinking"):  # размышления модели — приглушённо, отдельно от ответа
                    lines = r["thinking"].strip().splitlines()
                    shown = lines[:12] + ([f"… (+{len(lines) - 12})"] if len(lines) > 12 else [])
                    print(f"  {C['d']}Размышления (thinking):{C['0']}")
                    for ln in shown:
                        print(f"  {C['d']}│ {ln[:200]}{C['0']}")
                if r.get("reply"):
                    sp = r.get("speed") or {}
                    extra = f"  {C['d']}({sp['gen_tok_s']} ток/с, {time.time() - t0:.0f} с){C['0']}" if sp.get("gen_tok_s") else ""
                    print(f"{C['g']}ИИ-ОС>{C['0']} {r['reply']}{extra}")
                else:
                    print(f"{C['y']}система>{C['0']} {r.get('error')}")
        except Exception as exc:  # noqa: BLE001
            print(f"  ошибка: {exc}")


if __name__ == "__main__":
    main()

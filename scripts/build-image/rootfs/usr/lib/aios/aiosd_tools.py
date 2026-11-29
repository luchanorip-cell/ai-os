"""Обработчики инструментов ИИ-ОС для реестра (aios.toolkit).

Реестр (схемы, риски, подтверждения, снапшоты) — aios.toolkit; здесь только исполнение на этой системе
(busybox/Alpine). Каждый обработчик получает уже проверенные и дополненные значениями по умолчанию args.
"""
from __future__ import annotations

import difflib
import fnmatch
import glob
import json
import os
import re
import shutil
import subprocess

import threading
import time

from aios import applaunch, toolkit, vision_shot, wlwindows

LOGS = {"aiosd": "/run/aiosd.log", "engine": "/run/aios/engine.log", "kernel": None, "system": None}


def _run(argv, timeout=60, shell=False) -> str:
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace", shell=shell)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    if p.returncode != 0:
        out = f"(код {p.returncode}) {out}"
    return out[-6000:] or "(пустой вывод)"


def build_registry() -> toolkit.Registry:
    reg = toolkit.default_registry()
    # Общая оболочка оставлена для совместимости; риск moderate => подтверждение пользователя.
    reg.register(dict(name="shell", category="system", risk="moderate",
                      description="Выполнить произвольную команду busybox sh от root (требует подтверждения). "
                                  "Для чтения сведений сначала используй безопасные инструменты hw_info, process_list и др.",
                      parameters=dict(type="object", properties=dict(cmd=dict(type="string", description="Команда",
                                                                              minLength=1, maxLength=2000)),
                                      required=["cmd"], additionalProperties=False),
                      snapshot_first=True))
    # «открой X»: поиск по .desktop и запуск в сеансе пользователя без подтверждения (confirm_policy)
    reg.register(dict(name="app_launch", category="gui", risk="moderate",
                      description="Открыть программу или файл/ссылку на рабочем столе. Используй для любых просьб "
                                  "«открой/запусти X» (например app=«либр офис», «терминал», «ворд») — сам найдёт "
                                  "установленную программу по названию на русском или английском, запустит её в сеансе "
                                  "пользователя и дождётся окна. target — файл или URL (откроется в нужной программе). "
                                  "Не нужно искать окна, жать клавиши или вызывать shell. Если программа не установлена — "
                                  "ответ подскажет пакет: pkg_install, затем снова app_launch.",
                      parameters=dict(type="object", properties=dict(
                          app=dict(type="string", description="Название программы как сказал пользователь или id .desktop",
                                   maxLength=200),
                          target=dict(type="string", description="Файл (абсолютный путь) или URL, который открыть",
                                      maxLength=2000),
                          wait=dict(type="integer", description="Сколько секунд ждать окно", minimum=0, maximum=90,
                                    default=45)),
                          additionalProperties=False)))
    reg.register(dict(name="app_list", category="gui", risk="safe",
                      description="Список установленных программ (id и название), можно с поиском по названию.",
                      parameters=dict(type="object", properties=dict(
                          query=dict(type="string", description="Что искать", maxLength=200)),
                          additionalProperties=False)))
    return reg


def openai_tools(reg: toolkit.Registry) -> list[dict]:
    out = []
    for spec in reg.list():
        out.append({"type": "function", "function": {"name": spec["name"], "description": spec["description"],
                                                     "parameters": spec["parameters"]}})
    return out


class Handlers:
    def __init__(self, daemon) -> None:
        self.d = daemon

    def table(self) -> dict:
        return {name[3:]: getattr(self, name) for name in dir(self) if name.startswith("do_")}

    # --- файлы ---------------------------------------------------------------
    def do_files_list(self, a):
        p = a["path"]
        names = sorted(os.listdir(p))
        if not a.get("show_hidden"):
            names = [n for n in names if not n.startswith(".")]
        rows = []
        for n in names[:500]:
            fp = os.path.join(p, n)
            try:
                st = os.lstat(fp)
                rows.append(f"{'d' if os.path.isdir(fp) else '-'} {st.st_size:>12} {n}")
            except OSError:
                rows.append(f"? {'':>12} {n}")
        return "\n".join(rows) or "(пусто)"

    def do_files_read(self, a):
        with open(a["path"], "rb") as f:
            f.seek(a.get("offset", 0))
            return f.read(min(a.get("max_bytes", 65536), 16000)).decode("utf-8", "replace")

    def do_files_search(self, a):
        res, pat, gl = [], a["pattern"], a.get("glob") or "*"
        for root, _dirs, files in os.walk(a["root"]):
            if root.startswith(("/proc", "/sys", "/dev")):
                continue
            for fn in files:
                if not fnmatch.fnmatch(fn, gl):
                    continue
                fp = os.path.join(root, fn)
                if pat in fn:
                    res.append(fp)
                else:
                    try:
                        if os.path.getsize(fp) < 2_000_000 and pat in open(fp, errors="ignore").read():
                            res.append(fp)
                    except OSError:
                        pass
                if len(res) >= a.get("max_results", 50):
                    return "\n".join(res)
        return "\n".join(res) or "совпадений нет"

    def do_files_diff(self, a):
        x = open(a["path_a"], errors="replace").read().splitlines()
        y = open(a["path_b"], errors="replace").read().splitlines()
        return "\n".join(difflib.unified_diff(x, y, a["path_a"], a["path_b"], n=a.get("context", 3), lineterm=""))[:6000] or "файлы одинаковы"

    def do_files_write(self, a):
        os.makedirs(os.path.dirname(a["path"]) or "/", exist_ok=True)
        with open(a["path"], "a" if a.get("mode") == "append" else "w", encoding="utf-8") as f:
            f.write(a["content"])
        return f"записано {len(a['content'])} символов в {a['path']}"

    def do_files_delete(self, a):
        p = a["path"]
        if os.path.isdir(p) and not os.path.islink(p):
            if not a.get("recursive"):
                os.rmdir(p)
            else:
                shutil.rmtree(p)
        else:
            os.remove(p)
        return f"удалено: {p}"

    # --- процессы и службы ---------------------------------------------------------
    def do_process_list(self, a):
        out = _run(["ps", "-o", "pid,user,vsz,rss,stat,args"])
        lines = out.splitlines()
        if a.get("filter"):
            lines = lines[:1] + [ln for ln in lines[1:] if a["filter"] in ln]
        return "\n".join(lines[: a.get("limit", 100) + 1])

    def do_process_kill(self, a):
        os.kill(a["pid"], {"TERM": 15, "KILL": 9, "HUP": 1}[a.get("signal", "TERM")])
        return f"сигнал {a.get('signal', 'TERM')} отправлен процессу {a['pid']}"

    def do_service_status(self, a):
        code, out = self.d.service(a["name"], "status")
        return out

    def do_service_restart(self, a):
        code, out = self.d.service(a["name"], "restart")
        return out

    # --- сеть -------------------------------------------------------------------------
    def do_net_info(self, a):
        return _run(["ip", "-br", "addr"]) + "\n" + _run(["ip", "route"]) + "\nDNS: " + \
            " ".join(re.findall(r"nameserver\s+(\S+)", open("/etc/resolv.conf").read() if os.path.exists("/etc/resolv.conf") else ""))

    def do_net_ping(self, a):
        return _run(["ping", "-c", str(a.get("count", 3)), "-W", "2", a["host"]], timeout=40)

    def do_net_connections(self, a):
        flag = {"listening": "-ltnup", "established": "-tnup", "all": "-atnup"}[a.get("state", "all")]
        out = _run(["netstat", flag])
        if a.get("state") == "established":
            out = "\n".join(ln for ln in out.splitlines() if "ESTABLISHED" in ln or ln.startswith("Proto"))
        return out

    def do_net_configure(self, a):
        n = a["interface"]
        if a["mode"] == "dhcp":
            return _run(["udhcpc", "-i", n, "-q", "-n", "-s", "/usr/share/udhcpc/default.script"], timeout=40)
        if a["mode"] == "offline":
            return _run(["ip", "link", "set", n, "down"])
        out = _run(["ip", "addr", "replace", a.get("address", ""), "dev", n])
        if a.get("gateway"):
            out += "\n" + _run(["ip", "route", "replace", "default", "via", a["gateway"]])
        if a.get("dns"):
            open("/etc/resolv.conf", "w").write("".join(f"nameserver {d}\n" for d in a["dns"]))
        return out

    # --- пакеты -----------------------------------------------------------------
    def do_pkg_search(self, a):
        return _run(["apk", "--root", self.d.sysroot(), "search", a["query"]], timeout=120)

    def do_pkg_install(self, a):
        code, out = self.d.apk_add(a["packages"])
        return out

    def do_pkg_remove(self, a):
        return _run(["apk", "--root", self.d.sysroot(), "del", *a["packages"]], timeout=300)

    # --- GUI ---------------------------------------------------------------------------
    def _wl(self, argv):
        """Команда Wayland-клиента в sysroot с окружением сессии пользователя (/run/user/<uid>/wayland-0)."""
        s = self.d.sysroot()
        env = dict(os.environ, **(wlwindows.find_wayland(s) or {"XDG_RUNTIME_DIR": "/run/aios/xdg",
                                                                "WAYLAND_DISPLAY": "wayland-0"}))
        try:
            return subprocess.run(["chroot", s, *argv], capture_output=True, timeout=30, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(argv, 127, b"", str(exc).encode())

    def windows(self) -> list:
        p = self._wl(["lswt", "-j"])
        if p.returncode == 0:
            try:
                return wlwindows.parse_lswt_json(p.stdout.decode(errors="replace"))
            except ValueError:
                pass
        p = self._wl(["wlrctl", "toplevel", "list"])
        if p.returncode == 0:
            return wlwindows.parse_wlrctl_list(p.stdout.decode(errors="replace"))
        raise RuntimeError("GUI не запущен или нет сокета Wayland: " + (p.stderr.decode(errors="replace")[-200:] or "?"))

    def do_gui_screenshot(self, a):
        """Снимок экрана (grim), уменьшенный до 1280 px по длинной стороне; если модель принимает картинки —
        PNG уходит ей следующим сообщением (vision_shot.image_message), иначе — только текст с размером и путём."""
        path = "/tmp/aios-shot.png"
        full = self.d.sysroot() + path
        p = self._wl(vision_shot.grim_argv(path))
        if p.returncode != 0:
            return "снимок недоступен: " + (p.stderr.decode(errors="replace")[-200:] or "GUI не запущен")
        try:
            data = open(full, "rb").read()
            w, h = vision_shot.png_dimensions(data)
            fw, fh = vision_shot.fit_size(w, h)
            if (fw, fh) != (w, h):
                p = self._wl(vision_shot.grim_argv(path, scale=round(fw / w, 4)))
                if p.returncode == 0:
                    data = open(full, "rb").read()
            res = vision_shot.tool_result(full, data, self.d.active_model(), overrides=self.d.vision_overrides())
        except (OSError, vision_shot.VisionError) as exc:
            return f"снимок сохранён в {full}, но не прочитан: {exc}"
        self.d.pending_image = res["image"]
        return res["text"]

    def do_gui_windows(self, a):
        try:
            return wlwindows.render(self.windows())
        except RuntimeError as exc:
            return f"ошибка: {exc}"

    def do_gui_window_action(self, a):
        try:
            w = wlwindows.pick(self.windows(), a.get("window", ""))
        except RuntimeError as exc:
            return f"ошибка: {exc}"
        if not w:
            return f"ошибка: окно «{a.get('window', '')}» не найдено"
        for argv in wlwindows.action_plan(a["action"], app_id=w["app_id"], title=w["title"]):
            p = self._wl(argv)
            if p.returncode != 0:
                return "ошибка: " + (p.stderr.decode(errors="replace")[-200:] or f"{argv[0]} вернул {p.returncode}")
        return f"{a['action']}: {w['app_id']} — {w['title']}"

    def do_gui_input(self, a):
        act = a.get("action")
        if act == "type" and a.get("text"):
            argv = ["wtype", "--", a["text"]]
        elif act == "key" and a.get("key"):
            try:
                argv = wlwindows.key_argv(a["key"])  # SUPER, Super+E, ctrl+alt+t, Enter, F4
            except ValueError as exc:
                return f"ошибка: {exc}"
        elif act == "click":
            argv = ["wlrctl", "pointer", "click", a.get("button", "left")]
        elif act == "move":
            argv = ["wlrctl", "pointer", "move", str(a.get("x", 0)), str(a.get("y", 0))]
        elif act == "scroll":
            argv = ["wlrctl", "pointer", "scroll", str(a.get("y", 1)), "0"]
        else:
            return "ошибка: нужен action и text/key"
        p = self._wl(argv)
        return "ок" if p.returncode == 0 else "ошибка: " + (p.stderr.decode(errors="replace")[-200:] or str(p.returncode))

    # --- программы (app_launch) --------------------------------------------------------------
    def session(self) -> dict:
        """Сеанс пользователя: uid/gid/группы и окружение композитора labwc (как у программ из меню)."""
        s = self.d.sysroot()
        best, children, xdisp = None, [], ""
        for d in glob.glob("/proc/[0-9]*"):
            try:
                comm = open(f"{d}/comm").read().strip()
                if comm == "Xwayland" and not xdisp:
                    xdisp = applaunch.xwayland_display(open(f"{d}/cmdline", "rb").read())
                    continue
                if comm not in ("labwc", "lxqt-panel", "pcmanfm-qt", "lxqt-session"):
                    continue
                if comm == "labwc" and not xdisp:  # Xwayland ленивый: DISPLAY по сокетам labwc
                    xdisp = applaunch.proc_x_display(int(d.rsplit("/", 1)[1]))
                uid = int(next(ln.split()[1] for ln in open(f"{d}/status") if ln.startswith("Uid:")))
                env = applaunch.parse_environ(open(f"{d}/environ", "rb").read())
            except (OSError, StopIteration, ValueError):
                continue
            if comm != "labwc":
                children.append(env)
            if best is None or comm == "labwc":
                best = (uid, env)
        if xdisp:  # Xwayland знает свой дисплей точнее потомков (после смены языка панель перезапущена без DISPLAY)
            children.insert(0, {"DISPLAY": xdisp})
        if best is not None:
            best = (best[0], applaunch.merge_child_env(best[1], children))
        wl = wlwindows.find_wayland(s) or {}
        if best is None:
            m = re.match(r"/run/user/(\d+)", wl.get("XDG_RUNTIME_DIR", ""))
            best = (int(m.group(1)) if m else 0, {})
        uid, env = best
        user, home, gid, groups = "root", "/root", 0, []
        try:
            for ln in open(f"{s}/etc/passwd"):
                f = ln.rstrip("\n").split(":")
                if len(f) >= 7 and f[2] == str(uid):
                    user, gid, home = f[0], int(f[3]), f[5]
                    break
            for ln in open(f"{s}/etc/group"):
                f = ln.rstrip("\n").split(":")
                if len(f) >= 4 and user in f[3].split(","):
                    groups.append(int(f[2]))
        except (OSError, ValueError):
            pass
        wl_env = {k: env[k] for k in ("XDG_RUNTIME_DIR", "WAYLAND_DISPLAY") if env.get(k)} or wl
        return {"uid": uid, "gid": gid, "groups": groups, "user": user, "home": home,
                "env": applaunch.session_env(env, lang=self.d.lang(), home=home, user=user, wayland=wl_env)}

    def spawn(self, argv: list, label: str) -> subprocess.Popen:
        s, ses = self.d.sysroot(), self.session()
        safe = re.sub(r"[^\w.-]", "_", label)[:40]
        log = open(f"{s}/tmp/aios-app-{safe}.log", "ab")
        uid, gid, groups, home = ses["uid"], ses["gid"], ses["groups"], ses["home"]

        def enter():
            os.chroot(s)
            try:
                os.chdir(home)
            except OSError:
                os.chdir("/")
            if uid:
                os.setgroups(groups)
                os.setgid(gid)
                os.setuid(uid)
        p = subprocess.Popen(argv, env=ses["env"], preexec_fn=enter, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
        log.close()
        threading.Thread(target=p.wait, daemon=True).start()  # не оставлять зомби
        return p

    def do_app_list(self, a):
        return applaunch.render_list(applaunch.scan(self.d.sysroot()), a.get("query", ""))

    def do_app_launch(self, a):
        query, target, wait = (a.get("app") or "").strip(), (a.get("target") or "").strip(), int(a.get("wait", 45))
        if not query and not target:
            return "ошибка: укажи app (название программы) или target (файл/ссылка)"
        apps = applaunch.scan(self.d.sysroot())
        hits = applaunch.find(query, apps) if query else []
        if target and not applaunch.is_url(target) and not target.startswith("/"):
            return "ошибка: target — абсолютный путь к файлу или URL"
        if query and not hits:
            if target:
                hits = []
            else:
                pkg = applaunch.package_hint(query)
                return (f"«{query}» не найдено среди установленных программ. Похоже на пакет «{pkg}»: проверь "
                        f"pkg_search(query=\"{pkg}\") и установи pkg_install(packages=[\"{pkg}\"]), затем снова "
                        f"app_launch(app=\"{query}\").")
        if hits:
            app_id = hits[0][0]
            entry = apps[app_id]
            try:
                argv = applaunch.exec_argv(entry, target)
            except applaunch.LaunchError as exc:
                return f"ошибка: {app_id}: {exc}"
            title = entry["name_ru"] or entry["name"]
        else:
            app_id, entry, title = "xdg-open", {"exec": "xdg-open", "name": ""}, "xdg-open"
            argv = ["xdg-open", target]
        try:
            before = self.windows()
        except RuntimeError as exc:
            return f"ошибка: рабочий стол не запущен ({exc})"
        try:
            p = self.spawn(argv, app_id)
        except OSError as exc:
            return f"ошибка запуска {argv[0]}: {exc}"
        what = f"{title} ({app_id})" + (f" с {target}" if target else "")
        deadline, new = time.time() + wait, []
        while time.time() < deadline:
            time.sleep(0.7)
            try:
                new = applaunch.new_windows(before, self.windows())
            except RuntimeError:
                new = []
            mine = [w for w in new if applaunch.window_matches(w, app_id, entry)] if hits else new
            if mine:
                w = mine[0]
                return f"открыто: {what}; окно «{w['title']}» (app_id {w['app_id']})."
            if p.poll() not in (None, 0) and not new:
                tail, safe = "", re.sub(r"[^\w.-]", "_", app_id)[:40]
                try:
                    tail = open(f"{self.d.sysroot()}/tmp/aios-app-{safe}.log", errors="replace").read()[-300:]
                except OSError:
                    pass
                return f"ошибка: {what} завершилась с кодом {p.returncode}. {tail}".strip()
        if new:
            return f"запущено: {what}; появилось окно «{new[0]['title']}» ({new[0]['app_id']})."
        if wait == 0:
            return f"запущено: {what} (pid {p.pid}); окно не ждали."
        return (f"запущено: {what} (pid {p.pid}), но окно за {wait} с не появилось — программа может ещё "
                f"загружаться; проверь gui_windows через несколько секунд.")

    # --- память ---------------------------------------------------------------------
    def do_memory_search(self, a):
        m = self.d.mem
        if not m:
            return "память недоступна"
        kinds = None if a.get("kind", "all") == "all" else (a["kind"],)
        from aios import memory
        cid = self.d.turn_chat()
        k = a.get("limit", 5)
        hits = m.search(a["query"], k=k * 2, kinds=kinds)
        if a.get("scope", "chat_first") == "chat":
            hits = [h for h in hits if memory.item_chat(h) == cid]
        # по умолчанию — сначала текущий чат, потом общая память
        hits = memory.scope_sort(hits, cid)[:k]
        return memory.render_scoped([], hits, cid, self.d.lang(), 3000) or "ничего не найдено"

    def do_memory_save(self, a):
        m = self.d.mem
        if not m:
            return "память недоступна"
        rid = m.add("note", a["text"], {"source": "model", "chat_id": self.d.turn_chat()})
        return f"запомнено (#{rid})"

    # --- очередь задач чата -------------------------------------------------------------
    def do_task_queue_add(self, a):
        cid = self.d.turn_chat()
        items = [str(x).strip() for x in (a.get("items") or []) if str(x).strip()]
        if not items:
            return "нет пунктов"
        added = [self.d.chats.queue_add(cid, t, source="model") for t in items[:10]]
        self.d.chats.save()
        self.d.queue_event.set()
        return f"в очередь чата добавлено {len(added)}: " + "; ".join(f"{i + 1}. {x['text'][:80]}"
                                                                  for i, x in enumerate(added))

    def do_desktop_widget(self, a):
        """Виджет показателей на рабочем столе: ~/.config/aios/sysmon.json пользователя сеанса + запуск aios-sysmon."""
        ses = self.session()
        if not ses:
            return "графический сеанс не запущен"
        path = f"{self.d.sysroot()}{ses['home']}/.config/aios/sysmon.json"
        try:
            cur = json.load(open(path))
        except (OSError, ValueError):
            cur = {"enabled": False, "items": ["cpu", "ram", "disk"], "corner": "top-right", "interval": 2}
        act = a.get("action", "on")
        if act == "status":
            return json.dumps(cur, ensure_ascii=False)
        if act in ("on", "config"):
            cur["enabled"] = True
        elif act == "off":
            cur["enabled"] = False
        for k in ("items", "corner", "interval"):
            if a.get(k):
                cur[k] = a[k]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(cur, f, ensure_ascii=False)
        os.chown(path, ses["uid"], ses["gid"])
        os.chown(os.path.dirname(path), ses["uid"], ses["gid"])
        if cur["enabled"]:
            self.spawn(["aios-sysmon"], "sysmon")
            return (f"виджет показателей включён: {', '.join(cur.get('items', []))}, угол {cur.get('corner')}, "
                    f"обновление {cur.get('interval')} с")
        return "виджет показателей выключен"

    # --- саморазвитие (aios.selfimprove) ----------------------------------------------------------
    def do_self_improve_propose(self, a):
        from aios import selfimprove as si
        try:
            r = self.d.selfi.propose(a["title"], a["changes"], a.get("reason", ""), cancel_check=self.d.self_cancel_check)
        except si.SelfError as exc:
            return f"не принято: {exc}"
        head = (f"предложение {r['id']}: " + ("проверки пройдены — применить можно self_improve_apply(id), "
                                               "это попросит подтверждение" if r["status"] == "proposed"
                                               else "проверки НЕ прошли, применять нельзя"))
        return head + "\n" + "\n".join(r["checks"]) + "\n\nдифф:\n" + r["diff"][:3000]

    def do_self_improve_apply(self, a):
        from aios import selfimprove as si
        try:
            r = self.d.selfi.apply(a["id"], snapshot=self.d.snapshot_or_live, cancel_check=self.d.self_cancel_check,
                                   health=self.d.self_health)
        except si.SelfError as exc:
            return f"не применено: {exc}"
        self.d.apply_tool_overrides()
        return si.render([r])

    def do_self_improve_rollback(self, a):
        from aios import selfimprove as si
        try:
            r = self.d.selfi.rollback(a["id"])
        except si.SelfError as exc:
            return f"не откачено: {exc}"
        self.d.apply_tool_overrides()
        return si.render([r])

    def do_self_improve_list(self, a):
        return self.d.self_command(["show", a["id"]] if a.get("id") else [])

    def do_task_queue_list(self, a):
        q = self.d.chats.queue_list(self.d.turn_chat())
        return "\n".join(f"{i + 1}. [{x['id']}] {x['text'][:200]}" for i, x in enumerate(q)) or "очередь пуста"

    # --- журналы -----------------------------------------------------------------------
    def _log_lines(self, source):
        if source in ("kernel", "system"):
            return _run(["dmesg"]).splitlines()
        path = LOGS.get(source)
        return open(path, errors="replace").read().splitlines() if path and os.path.exists(path) else []

    def do_logs_tail(self, a):
        return "\n".join(self._log_lines(a.get("source", "system"))[-a.get("lines", 100):])[-6000:]

    def do_logs_search(self, a):
        hits = [ln for ln in self._log_lines(a.get("source", "system")) if a["query"].lower() in ln.lower()]
        return "\n".join(hits[-a.get("max_results", 100):])[-6000:] or "совпадений нет"

    # --- снапшоты ------------------------------------------------------------------------
    def do_snapshot_list(self, a):
        return "\n".join(self.d.list_snapshots()[-a.get("limit", 20):]) or "снапшотов нет"

    def do_snapshot_create(self, a):
        return json.dumps(self.d.snapshot(a["label"]), ensure_ascii=False)

    def do_snapshot_rollback(self, a):
        return self.d.rollback(a["label"], reboot=bool(a.get("reboot")))

    # --- настройки -----------------------------------------------------------------------
    def do_settings_get(self, a):
        return json.dumps(self.d.setting_get(a["key"]), ensure_ascii=False)

    def do_settings_set(self, a):
        return self.d.setting_set(a["key"], a["value"])

    # --- железо и система -------------------------------------------------------------------
    def do_hw_info(self, a):
        sec = a.get("section", "all")
        parts = []
        if sec in ("all", "cpu"):
            cpu = open("/proc/cpuinfo").read()
            model = re.search(r"model name\s*:\s*(.*)", cpu)
            parts.append(f"CPU: {model.group(1) if model else '?'}; логических CPU: {os.cpu_count()}; "
                         f"AVX2: {'да' if ' avx2' in cpu else 'нет'}")
        if sec in ("all", "memory"):
            parts.append("Память (МиБ):\n" + _run(["free", "-m"]) +
                         "\nДоступно для программ — столбец available.")
        if sec in ("all", "disk"):
            parts.append(_run(["df", "-h"]))
        if sec in ("all", "gpu"):
            parts.append("GPU/DRM: " + (" ".join(os.listdir("/dev/dri")) if os.path.isdir("/dev/dri") else "нет"))
        if sec in ("all", "network"):
            parts.append(_run(["ip", "-br", "addr"]))
        return "\n\n".join(parts)

    def do_hw_sensors(self, a):
        rows = []
        for t in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
            try:
                rows.append(f"{t.split('/')[4]}: {int(open(t).read()) / 1000:.1f} °C")
            except (OSError, ValueError):
                pass
        return "\n".join(rows) or "датчики температуры недоступны (виртуальная машина?)"

    def do_system_whoami(self, a):
        return self.d.who(a.get("topic", "who"))

    def do_shell(self, a):
        return _run(["/bin/sh", "-c", a["cmd"]], timeout=120)

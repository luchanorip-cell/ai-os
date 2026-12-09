"""Фоновые службы aiosd.

* perf (aios.perf_desktop): cgroups v2 — сеанс рабочего стола выше по CPU, llama-server ниже
  (cpu.weight, cpu.max, memory.low/high); LP_NUM_THREADS для программной отрисовки; хронология старта
  сеанса (/run/aios/session-events) и замер кадров (aios-frameprobe → parse_frame_log).
* watch (aios.window_watch): окна рабочего стола (lswt) → события «открыто/закрыто/сессия фокуса» в память,
  в том числе для программ, открытых без ИИ; приватные окна (пароли, инкогнито) — без заголовка.
* idle (aios.idle_summary): в простое выжимка текущего диалога и факты о пользователе — в память.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time

from aios import idle_summary, perf_desktop, window_watch

CG_ROOT = "/sys/fs/cgroup"
CG = CG_ROOT + "/aios"
EVENTS = "/run/aios/session-events"
FRAMES = "/tmp/aios-frames.log"  # внутри sysroot
# python-программы ИИ-ОС: comm у них «python3», группа — по имени скрипта
SCRIPT_COMM = {"aiosd.py": "aiosd", "askbar.py": "aios-askbar", "startmenu.py": "aios-panel",
               "settings.py": "aios-chat", "aios-chat.py": "aios-chat", "aios-chat-qt.py": "aios-chat"}


def effective_comm(comm: str, cmdline: list[str]) -> str:
    """Имя процесса для perf_desktop.classify_process: у python-скриптов ИИ-ОС — по имени скрипта."""
    if not comm.startswith("python"):
        return comm
    for arg in cmdline[1:3]:
        base = os.path.basename(arg)
        if base == "chat.py":
            return "aios-panel" if "--panel" in cmdline else "aios-chat"
        if base in SCRIPT_COMM:
            return SCRIPT_COMM[base]
    return comm


def read_events(text: str) -> list[tuple[str, float]]:
    """Отметки старта сеанса «имя uptime»; после перезапуска сеанса — только последний запуск."""
    ev: list[tuple[str, float]] = []
    for ln in text.splitlines():
        f = ln.split()
        if len(f) != 2:
            continue
        try:
            t = float(f[1])
        except ValueError:
            continue
        if f[0] == "session-sh":
            ev = [e for e in ev if e[0] in ("kernel", "aiosd", "gui-start")]
        ev = [e for e in ev if e[0] != f[0]] + [(f[0], t)]
    return ev


class Perf:
    def __init__(self, d):
        self.d = d
        self.state: dict = {"cgroups": "не настроены"}
        self.moved = 0

    def setup(self) -> dict:
        cpus = os.cpu_count() or 1
        mem_mb = 0
        try:
            for ln in open("/proc/meminfo"):
                if ln.startswith("MemTotal:"):
                    mem_mb = int(ln.split()[1]) // 1024
        except OSError:
            pass
        st: dict = {"cpus": cpus, "mem_mb": mem_mb, "errors": []}
        try:
            if not os.path.exists(CG_ROOT + "/cgroup.controllers"):
                os.makedirs(CG_ROOT, exist_ok=True)
                subprocess.run(["mount", "-t", "cgroup2", "none", CG_ROOT], capture_output=True, timeout=10)
            avail = open(CG_ROOT + "/cgroup.controllers").read().split()
        except OSError as exc:
            self.state = {"cgroups": f"cgroup2 недоступен: {exc}"}
            return self.state
        plan = perf_desktop.cgroup_plan(cpus, max(256, mem_mb))
        if "memory" not in avail:  # ядро без CONFIG_MEMCG
            plan = {g: {k: v for k, v in kv.items() if not k.startswith("memory.")} for g, kv in plan.items()}
        for cmd in perf_desktop.cgroup_commands(plan, CG):
            if "memory" not in avail:
                cmd = cmd.replace("+cpu +memory", "+cpu")
            p = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=10)
            if p.returncode:
                st["errors"].append(f"{cmd}: {p.stderr.strip()[-120:]}")
        st.update(controllers=avail, plan=plan, cgroups="ok" if not st["errors"] else "частично")
        llm_threads = 0
        if self.d.backend == "builtin":
            llm_threads = int((self.d.engine_info.get("tune") or {}).get("threads") or max(1, cpus - 1))
        st["llvmpipe_threads"] = perf_desktop.llvmpipe_threads(cpus, llm_threads)
        try:
            if os.path.isdir("/aios/etc"):
                open("/aios/etc/perf.env", "w").write(f"LP_NUM_THREADS={st['llvmpipe_threads']}\n")
        except OSError as exc:
            st["errors"].append(f"perf.env: {exc}")
        self.state = st
        return st

    def classify_all(self) -> dict:
        counts: dict = {}
        for pid in (p for p in os.listdir("/proc") if p.isdigit()):
            try:
                cmd = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
                if not cmd or not cmd[0]:
                    continue  # потоки ядра
                comm = open(f"/proc/{pid}/comm").read().strip()
                grp = perf_desktop.classify_process(effective_comm(comm, [c.decode(errors="replace") for c in cmd if c]))
                if not grp:
                    continue
                counts[grp] = counts.get(grp, 0) + 1
                cur = open(f"/proc/{pid}/cgroup").read().strip().rpartition("::")[2]
                if cur != f"/aios/{grp}":
                    with open(f"{CG}/{grp}/cgroup.procs", "w") as f:
                        f.write(pid)
                    self.moved += 1
            except OSError:
                continue
        return counts

    def loop(self) -> None:
        time.sleep(3)
        try:
            self.setup()
        except Exception as exc:  # noqa: BLE001
            self.state = {"cgroups": f"ошибка: {exc}"}
        while True:
            if self.state.get("cgroups") in ("ok", "частично"):
                try:
                    self.state["groups"] = self.classify_all()
                except Exception as exc:  # noqa: BLE001
                    self.state["classify_error"] = str(exc)
            time.sleep(10)

    def timeline(self) -> dict:
        try:
            ev = read_events(open(EVENTS).read())
        except OSError:
            ev = []
        ev = [("kernel", 0.0)] + [e for e in ev if e[0] != "kernel"]
        if len(ev) < 2:
            return {"error": "нет отметок старта сеанса"}
        return perf_desktop.session_timeline(ev, budget_ms=60000)

    def frames(self, seconds: float = 3.0) -> dict:
        """Замер кадров: окно aios-frameprobe анимируется в сеансе пользователя и пишет время каждого кадра."""
        s = self.d.sysroot()
        try:
            os.remove(s + FRAMES)
        except OSError:
            pass
        t = self.d.tools_obj
        p = t.spawn(["python3", "/usr/lib/aios-desktop/frameprobe.py", "--seconds", str(seconds), "--out", FRAMES],
                    "frameprobe")
        try:
            p.wait(timeout=seconds + 20)
        except subprocess.TimeoutExpired:
            p.kill()
            return {"error": "замер не закончился"}
        try:
            lines = open(s + FRAMES).read().splitlines()
            return perf_desktop.parse_frame_log(lines)
        except (OSError, perf_desktop.PerfError) as exc:
            return {"error": f"нет кадров: {exc}"}

    def report(self, frames: bool = False) -> dict:
        out = {"cgroups": self.state, "moved": self.moved, "timeline": self.timeline()}
        if frames:
            out["frames"] = self.frames()
        try:
            out["cpu_weight"] = {g: open(f"{CG}/{g}/cpu.weight").read().strip()
                                 for g in perf_desktop.GROUPS if os.path.exists(f"{CG}/{g}/cpu.weight")}
        except OSError:
            pass
        return out


def render_perf(r: dict, lang: str = "ru") -> str:
    en = lang == "en"
    c = r.get("cgroups", {})
    lines = [("Performance" if en else "Производительность рабочего стола (047)") + ":"]
    lines.append(f"- cgroups: {c.get('cgroups')}; " + ("weights " if en else "веса ") +
                 ", ".join(f"{g}={w}" for g, w in (r.get("cpu_weight") or {}).items()) +
                 (f"; {'processes' if en else 'процессов'}: {c.get('groups')}" if c.get("groups") else ""))
    if c.get("errors"):
        lines.append("- " + ("errors" if en else "ошибки") + ": " + "; ".join(c["errors"][:3]))
    if c.get("llvmpipe_threads"):
        lines.append(f"- LP_NUM_THREADS={c['llvmpipe_threads']}")
    tl = r.get("timeline") or {}
    if tl.get("steps"):
        lines.append(("- session start: " if en else "- старт сеанса: ") + f"{tl['total_ms']} ms; " +
                     " · ".join(f"{s['name']} {s['ms']} ms" for s in tl["steps"]))
    elif tl.get("error"):
        lines.append("- " + tl["error"])
    fr = r.get("frames")
    if fr:
        if fr.get("error"):
            lines.append(("- frames: " if en else "- кадры: ") + fr["error"])
        else:
            lines.append(("- frames: " if en else "- кадры: ") +
                         f"{fr['frames']}, {fr['fps']} fps, p50 {fr['p50_ms']} ms, p95 {fr['p95_ms']} ms, "
                         f"max {fr['max_ms']} ms, " + ("jank" if en else "рывков") + f" {fr['jank']}")
    return "\n".join(lines)


# --- наблюдатель окон ----------------------------------------------------------------------
OWN_APPS = ("aios-panel", "aios-askbar", "aios-start", "aios-chat", "aios-frameprobe", "lxqt-panel",
            "pcmanfm-qt", "aios-settings")


class Watch:
    def __init__(self, d, interval: float = 10.0):
        self.d, self.interval = d, interval
        self.w = window_watch.WindowWatcher(min_dwell_s=60.0)
        self.state: dict = {"state": "ждёт GUI", "events": 0, "last": ""}

    @staticmethod
    def own(ev: dict) -> bool:
        a = (ev.get("app_id") or "").lower()
        return not a or a in OWN_APPS or a.startswith("aios-")

    def tick(self, now: float | None = None) -> list[dict]:
        p = self.d.tools_obj._wl(["lswt", "-j"])
        if p.returncode != 0:
            self.state["state"] = "lswt недоступен"
            return []
        wins = window_watch.parse_lswt(p.stdout.decode(errors="replace"))
        out = []
        for ev in self.w.feed(wins, now or time.time()):
            if ev["type"] not in ("opened", "closed", "session") or self.own(ev):
                continue
            text = window_watch.memory_text(ev, self.d.lang())
            if text:
                self.d.remember("event", text, source="watcher", window=ev["type"], app_id=ev.get("app_id", ""))
                self.state["events"] += 1
                self.state["last"] = text
                out.append(ev)
        self.state["state"] = f"работает, окон {len(wins)}"
        if not self.d.perf_first_window and wins:
            self.d.perf_first_window = True
            # «первое окно» — часть старта сеанса, только если оно открылось в первую минуту после labwc
            try:
                ev = dict(read_events(open(EVENTS).read()))
                up = float(open("/proc/uptime").read().split()[0])
                if "labwc" in ev and up - ev["labwc"] < 60:
                    mark_event("first-window")
            except (OSError, ValueError):
                pass
        return out

    def loop(self) -> None:
        while True:
            if self.d.cfg.get("memory", {}).get("watch_windows", True) is not False and os.path.exists(
                    "/run/aios/session-user"):
                try:
                    self.tick()
                except Exception as exc:  # noqa: BLE001
                    self.state["state"] = f"ошибка: {exc}"
            time.sleep(self.interval)


def mark_event(name: str) -> None:
    try:
        up = open("/proc/uptime").read().split()[0]
        with open(EVENTS, "a") as f:
            f.write(f"{name} {up}\n")
    except OSError:
        pass


# --- выжимка в простое ---------------------------------------------------------------------
class Idle:
    def __init__(self, d):
        self.d = d
        self.upto = 0
        self.last_ts: float | None = None
        self.text = ""
        self.state: dict = {"reason": "ещё не проверялось", "runs": 0, "facts": 0}

    def cfg(self) -> dict:
        return dict(self.d.cfg.get("memory", {}).get("idle_summary") or {})

    def numbered(self) -> list[dict]:
        with self.d.lock:
            hist = list(self.d.history)
        return [{"id": i + 1, "role": m.get("role"), "content": m.get("content") if isinstance(m.get("content"), str)
                 else ""} for i, m in enumerate(hist)]

    def reset(self) -> None:
        self.upto, self.text = 0, ""

    def check(self, now: float | None = None, force: bool = False) -> str:
        now = now or time.time()
        hist = self.numbered()
        pending = len([m for m in hist if m["id"] > self.upto and m["role"] in ("user", "assistant", "tool")])
        ok, why = idle_summary.should_summarize(now=now, last_user_ts=self.d.last_user_ts or now,
                                                last_summary_ts=self.last_ts, pending_msgs=pending,
                                                busy=self.d.cancel.busy > 0, on_battery=False, cfg=self.cfg())
        if force and pending:
            ok, why = True, "по команде"
        self.state["reason"] = why
        if not ok:
            return why
        msgs, upto = idle_summary.select_messages(hist, self.upto, keep_last=0 if force else 4)
        if not msgs:
            self.state["reason"] = "нечего сжимать"
            return self.state["reason"]
        new = ""
        if self.d.model_ok:
            try:
                p = self.d.complete(idle_summary.build_prompt(self.text, msgs, lang=self.d.lang()), use_tools=False,
                                    service=True)  # слот 1: префикс чата не вытесняется
                new = self.d.reply_text(p).strip()
            except Exception as exc:  # noqa: BLE001
                self.state["model_error"] = str(exc)[:200]
        if not new:
            new = idle_summary.extractive_summary(msgs)
            self.state["fallback"] = True
        else:
            self.state["fallback"] = False
        self.text = idle_summary.merge_summary(self.text, new)
        self.upto, self.last_ts = upto, now
        self.d.remember("note", ("Выжимка диалога: " if self.d.lang() == "ru" else "Dialog summary: ") + new[:1500],
                        source="summary")
        facts = idle_summary.facts_from_summary(new)
        for f in facts[:10]:
            kind = f.get("kind") if f.get("kind") in ("fact", "preference") else "fact"
            self.d.remember(kind, f.get("text", ""), source="summary")
        self.state.update(runs=self.state["runs"] + 1, facts=self.state["facts"] + len(facts),
                          last=time.strftime("%H:%M:%S"), chars=len(self.text), reason="выжимка сделана")
        return f"выжимка: {len(msgs)} сообщений, фактов {len(facts)}" + (" (без модели)" if self.state["fallback"] else "")

    def loop(self) -> None:
        while True:
            time.sleep(60)
            try:
                self.check()
            except Exception as exc:  # noqa: BLE001
                self.state["reason"] = f"ошибка: {exc}"

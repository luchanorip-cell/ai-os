"""
Производительность рабочего стола ИИ-ОС: cgroups v2, llvmpipe, замеры кадров.
Только стандартная библиотека.
"""

import math
import re

GROUPS = ["session", "assistant", "llm", "background"]
SESSION_COMMS = {"labwc", "Xwayland", "pcmanfm-qt", "aios-chat", "aios-panel", "aios-askbar"}
LLM_COMMS = {"llama-server", "llama-cli", "ollama"}
BACKGROUND_COMMS = {"apk", "updatedb", "sha256sum", "zstd", "tar"}
MB = 1024 * 1024


class PerfError(Exception):
    pass


def cgroup_plan(cpus: int, mem_total_mb: int, *, llm_share: float = 0.75, llm_cpu_cap: bool = False) -> dict[str, dict[str, str]]:
    """Группы cgroups v2. Рабочий стол важнее llama-server за счёт cpu.weight (400 против 50) и memory.low.
    Жёсткий cpu.max для llm по умолчанию выключен: llama-server держит --threads по числу CPU, и квота 3 из 4 CPU
    давала простои потоков на барьерах (генерация 8B в ВМ 4 vCPU падала до 0.3–0.6 ток/с). memory.high llm —
    вся RAM за вычетом резерва сеанса (раньше 60 % RAM: веса 8B 5 ГиБ + KV упирались в порог и вытеснялись)."""
    if cpus < 1:
        raise PerfError("cpus must be >= 1")
    if mem_total_mb < 256:
        raise PerfError("mem_total_mb must be >= 256")
    if llm_share <= 0 or llm_share > 1:
        raise PerfError("llm_share must be in (0, 1]")

    mem_low = min(1024, int(mem_total_mb * 0.15))
    mem_high = max(int(mem_total_mb * 0.6), mem_total_mb - max(1536, int(mem_total_mb * 0.15)))

    if cpus == 1 or not llm_cpu_cap:
        cpu_max = "max 100000"
    else:
        quota = max(1, int(cpus * llm_share)) * 100000
        cpu_max = f"{quota} 100000"

    return {
        "session": {"cpu.weight": "400", "memory.low": str(mem_low * MB)},
        "assistant": {"cpu.weight": "100"},
        "llm": {"cpu.weight": "50", "cpu.max": cpu_max, "memory.high": str(mem_high * MB)},
        "background": {"cpu.weight": "10"},
    }


def cgroup_commands(plan: dict, root: str = "/sys/fs/cgroup/aios") -> list[str]:
    if not root.startswith("/"):
        raise PerfError("root must be absolute")
    if " " in root:
        raise PerfError("root must not contain spaces")

    for g in plan:
        if g not in GROUPS:
            raise PerfError(f"unknown group: {g}")

    parent = "/".join(root.rstrip("/").split("/")[:-1])
    if not parent:
        parent = "/"

    cmds = [
        f"mkdir -p {root}",
        f'echo "+cpu +memory" > {parent}/cgroup.subtree_control',
        f'echo "+cpu +memory" > {root}/cgroup.subtree_control',
    ]

    for g in GROUPS:
        if g not in plan:
            continue
        cmds.append(f"mkdir -p {root}/{g}")
        for key in sorted(plan[g]):
            cmds.append(f'echo "{plan[g][key]}" > {root}/{g}/{key}')

    return cmds


def classify_process(comm: str) -> str | None:
    if comm in LLM_COMMS:
        return "llm"
    if comm == "aiosd":
        return "assistant"
    if comm in SESSION_COMMS or comm.startswith("lxqt-"):
        return "session"
    if comm in BACKGROUND_COMMS:
        return "background"
    return None


def llvmpipe_threads(cpus: int, llm_threads: int = 0) -> int:
    if cpus < 1:
        raise PerfError("cpus must be >= 1")
    if llm_threads < 0:
        raise PerfError("llm_threads must be >= 0")
    return max(1, min(4, cpus - llm_threads))


def parse_frame_log(lines: list[str], *, jank_ms: float = 25.0) -> dict:
    frame_re = re.compile(r"^\s*frame\s+(\d+(?:\.\d+)?)\s*$")
    times = []
    for line in lines:
        m = frame_re.match(line)
        if m:
            times.append(float(m.group(1)))

    if len(times) < 2:
        raise PerfError("need at least 2 frames")

    if times[-1] == times[0]:
        raise PerfError("t_last == t_first")

    intervals = []
    for i in range(1, len(times)):
        diff = times[i] - times[i - 1]
        if diff < 0:
            raise PerfError("negative interval")
        intervals.append(diff)

    n = len(intervals)
    sorted_intervals = sorted(intervals)

    def percentile(p):
        idx = math.ceil(p / 100 * n) - 1
        return round(sorted_intervals[idx], 1)

    fps = round(1000 * (len(times) - 1) / (times[-1] - times[0]), 1)
    jank = sum(1 for iv in intervals if iv > jank_ms)

    return {
        "frames": len(times),
        "fps": fps,
        "p50_ms": percentile(50),
        "p95_ms": percentile(95),
        "max_ms": round(max(intervals), 1),
        "jank": jank,
    }


def session_timeline(events: list[tuple[str, float]], *, budget_ms: int | None = None) -> dict:
    if len(events) < 2:
        raise PerfError("need at least 2 events")

    names = [e[0] for e in events]
    if len(set(names)) != len(names):
        raise PerfError("duplicate event names")

    sorted_events = sorted(events, key=lambda e: e[1])

    steps = []
    for i in range(len(sorted_events) - 1):
        name1, t1 = sorted_events[i]
        name2, t2 = sorted_events[i + 1]
        ms = round((t2 - t1) * 1000)
        steps.append({"name": f"{name1}→{name2}", "ms": ms})

    total_ms = round((sorted_events[-1][1] - sorted_events[0][1]) * 1000)
    slowest = max(steps, key=lambda s: s["ms"])["name"]
    # For ties, pick the first one
    max_ms = max(s["ms"] for s in steps)
    for s in steps:
        if s["ms"] == max_ms:
            slowest = s["name"]
            break

    over_budget = None
    if budget_ms is not None:
        over_budget = total_ms > budget_ms

    return {
        "steps": steps,
        "total_ms": total_ms,
        "slowest": slowest,
        "over_budget": over_budget,
    }

"""Виджет системных показателей (ЦП, память, диск, сеть): чтение /proc и формат строк. Без Qt — для тестов."""
import json
import os
import time

CONF = os.path.expanduser("~/.config/aios/sysmon.json")
ITEMS = ("cpu", "ram", "disk", "net", "uptime")
CORNERS = ("top-right", "top-left", "bottom-right", "bottom-left")
DEFAULT = {"enabled": False, "items": ["cpu", "ram", "disk"], "corner": "top-right", "interval": 2}
LABEL = {"ru": dict(cpu="ЦП", ram="Память", disk="Диск", net="Сеть", uptime="Работает"),
         "en": dict(cpu="CPU", ram="Memory", disk="Disk", net="Network", uptime="Uptime")}


def normalize(cfg: dict) -> dict:
    out = dict(DEFAULT)
    if isinstance(cfg, dict):
        if isinstance(cfg.get("enabled"), bool):
            out["enabled"] = cfg["enabled"]
        items = [i for i in (cfg.get("items") or []) if i in ITEMS]
        if items:
            out["items"] = list(dict.fromkeys(items))
        if cfg.get("corner") in CORNERS:
            out["corner"] = cfg["corner"]
        try:
            out["interval"] = max(1, min(60, int(cfg.get("interval", out["interval"]))))
        except (TypeError, ValueError):
            pass
    return out


def load(path: str = CONF) -> dict:
    try:
        return normalize(json.load(open(path)))
    except (OSError, ValueError):
        return dict(DEFAULT)


def cpu_times(text: str) -> tuple[int, int]:
    f = [int(x) for x in text.splitlines()[0].split()[1:]]
    idle = f[3] + (f[4] if len(f) > 4 else 0)
    return sum(f), idle


def cpu_percent(prev: tuple[int, int], cur: tuple[int, int]) -> float:
    dt, di = cur[0] - prev[0], cur[1] - prev[1]
    return 0.0 if dt <= 0 else round(100.0 * (dt - di) / dt, 1)


def meminfo(text: str) -> tuple[int, int]:
    """(всего, занято) в КиБ; занято = MemTotal − MemAvailable."""
    v = {}
    for ln in text.splitlines():
        k, _, rest = ln.partition(":")
        try:
            v[k] = int(rest.split()[0])
        except (IndexError, ValueError):
            pass
    total = v.get("MemTotal", 0)
    return total, total - v.get("MemAvailable", v.get("MemFree", 0))


def net_bytes(text: str) -> int:
    n = 0
    for ln in text.splitlines()[2:]:
        name, _, rest = ln.partition(":")
        if name.strip() == "lo" or not rest:
            continue
        f = rest.split()
        n += int(f[0]) + int(f[8])
    return n


def human(kib: float) -> str:
    for unit in ("КиБ", "МиБ", "ГиБ", "ТиБ"):
        if kib < 1024 or unit == "ТиБ":
            return f"{kib:.0f} {unit}" if unit in ("КиБ", "МиБ") else f"{kib:.1f} {unit}"
        kib /= 1024
    return ""


def bar(pct: float, n: int = 10) -> str:
    k = max(0, min(n, round(pct / 100 * n)))
    return "█" * k + "░" * (n - k)


class Sampler:
    def __init__(self, root: str = "/"):
        self.root = root
        self.prev_cpu = None
        self.prev_net = None
        self.prev_t = None

    def sample(self, items, lang: str = "ru") -> list[tuple[str, str, float]]:
        L = LABEL.get(lang, LABEL["ru"])
        out = []
        now = time.time()
        for it in items:
            if it == "cpu":
                cur = cpu_times(open("/proc/stat").read())
                pct = cpu_percent(self.prev_cpu, cur) if self.prev_cpu else 0.0
                self.prev_cpu = cur
                out.append((L["cpu"], f"{pct:.0f} %", pct))
            elif it == "ram":
                total, used = meminfo(open("/proc/meminfo").read())
                pct = 100.0 * used / total if total else 0.0
                out.append((L["ram"], f"{human(used)} / {human(total)}", pct))
            elif it == "disk":
                st = os.statvfs(self.root)
                total = st.f_blocks * st.f_frsize / 1024
                used = total - st.f_bavail * st.f_frsize / 1024
                pct = 100.0 * used / total if total else 0.0
                out.append((L["disk"], f"{human(used)} / {human(total)}", pct))
            elif it == "net":
                b = net_bytes(open("/proc/net/dev").read())
                rate = (b - self.prev_net) / max(0.001, now - self.prev_t) / 1024 if self.prev_net is not None else 0
                self.prev_net, self.prev_t = b, now
                out.append((L["net"], f"{human(rate)}/с" if lang == "ru" else f"{human(rate)}/s", -1))
            elif it == "uptime":
                s = int(float(open("/proc/uptime").read().split()[0]))
                out.append((L["uptime"], f"{s // 3600} ч {s % 3600 // 60} мин" if lang == "ru"
                            else f"{s // 3600} h {s % 3600 // 60} min", -1))
        return out

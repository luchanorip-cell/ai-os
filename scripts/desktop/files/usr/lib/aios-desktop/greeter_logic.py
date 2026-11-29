"""
Экран входа и блокировки ИИ-ОС: список пользователей, задержка после ошибок,
политика блокировки, модель экрана блокировки, конфиг greetd.
Только стандартная библиотека.
"""

import re
from datetime import datetime

DEFAULT_LOCK = {"dim_after": 120, "lock_after": 300, "off_after": 600, "battery_factor": 0.5}

MONTHS_RU = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

WEEKDAYS_RU = [
    "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье",
]

MONTHS_EN = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

WEEKDAYS_EN = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
]


class GreeterError(Exception):
    pass


class AuthThrottle:
    def __init__(self, max_free: int = 3, base_delay: float = 2.0, max_delay: float = 60.0):
        if max_free < 0:
            raise GreeterError("max_free must be >= 0")
        if base_delay <= 0:
            raise GreeterError("base_delay must be > 0")
        if max_delay < base_delay:
            raise GreeterError("max_delay must be >= base_delay")
        self._max_free = max_free
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._failures = 0
        self._allowed_at = 0.0

    def record_failure(self, now: float) -> None:
        self._failures += 1
        if self._failures > self._max_free:
            delay = min(
                self._base_delay * 2 ** (self._failures - self._max_free - 1),
                self._max_delay,
            )
            self._allowed_at = now + delay

    def record_success(self) -> None:
        self._failures = 0
        self._allowed_at = 0.0

    def delay_left(self, now: float) -> float:
        remaining = self._allowed_at - now
        return max(0.0, remaining)

    @property
    def failures(self) -> int:
        return self._failures


def greeter_users(passwd_text: str, *, min_uid: int = 1000, max_uid: int = 60000) -> list[dict]:
    result = []
    for line in passwd_text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != 7:
            continue
        name, _, uid_s, gid_s, gecos, home, shell = parts
        try:
            uid = int(uid_s)
        except ValueError:
            continue
        if uid < min_uid or uid > max_uid:
            continue
        if shell.endswith("nologin") or shell == "/bin/false":
            continue
        display = gecos.split(",")[0].strip() if gecos else ""
        if not display:
            display = name
        result.append({
            "name": name,
            "uid": uid,
            "display": display,
            "home": home,
            "shell": shell,
        })
    result.sort(key=lambda u: u["uid"])
    return result


def greetd_config(command: str, *, user: str = "greeter", vt: int = 7) -> str:
    if not isinstance(vt, int) or vt < 1 or vt > 63:
        raise GreeterError("vt must be int 1..63")
    cmd = command.strip()
    if not cmd:
        raise GreeterError("command must be non-empty after strip")
    if "\n" in cmd:
        raise GreeterError("command must not contain newline")
    if not re.match(r"^[a-z_][a-z0-9_-]*$", user):
        raise GreeterError(f"invalid user: {user!r}")

    # Escape for TOML string
    escaped = cmd.replace("\\", "\\\\").replace('"', '\\"')

    return (
        f"[terminal]\n"
        f"vt = {vt}\n"
        f"\n"
        f"[default_session]\n"
        f'command = "{escaped}"\n'
        f'user = "{user}"\n'
    )


def lock_policy(idle_s: float, *, on_battery: bool = False,
                settings: dict | None = None) -> dict:
    if idle_s < 0:
        raise GreeterError("idle_s must be >= 0")

    cfg = dict(DEFAULT_LOCK)
    if settings:
        cfg.update(settings)

    factor = cfg["battery_factor"] if on_battery else 1.0

    dim_after = round(cfg["dim_after"] * factor)
    lock_after = round(cfg["lock_after"] * factor)
    off_after = round(cfg["off_after"] * factor)

    dim = dim_after > 0 and idle_s >= dim_after
    lock = lock_after > 0 and idle_s >= lock_after
    screen_off = off_after > 0 and idle_s >= off_after

    # If lock or screen_off, then dim too (if dim_after != 0)
    if (lock or screen_off) and dim_after > 0:
        dim = True

    return {"dim": dim, "lock": lock, "screen_off": screen_off}


def lock_screen_model(now: datetime, user: str, notifications: list,
                      lang: str = "ru") -> dict:
    if lang not in ("ru", "en"):
        raise GreeterError(f"unsupported lang: {lang}")

    time_str = f"{now.hour:02d}:{now.minute:02d}"

    if lang == "ru":
        wd = WEEKDAYS_RU[now.weekday()]
        month = MONTHS_RU[now.month - 1]
        date_str = f"{wd}, {now.day} {month}"
        hint = "Введите пароль"
    else:
        wd = WEEKDAYS_EN[now.weekday()]
        month = MONTHS_EN[now.month - 1]
        date_str = f"{wd}, {month} {now.day}"
        hint = "Enter password"

    return {
        "time": time_str,
        "date": date_str,
        "user": user,
        "notifications": len(notifications),
        "hint": hint,
    }

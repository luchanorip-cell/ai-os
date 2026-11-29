"""
Наблюдатель окон для памяти ИИ-ОС: разбор lswt, изменения, сессии фокуса,
приватность. Только стандартная библиотека.
"""

import json
import re

PRIVATE_APPS = {"keepassxc", "org.keepassxc.KeePassXC", "bitwarden"}
PRIVATE_TITLE = r"(?i)(парол|password|incognito|инкогнито|private|приватн)"


class WatchError(Exception):
    pass


def parse_lswt(text: str) -> list[dict]:
    # Fix unquoted identifiers: "identifier": 3a7f01 → "identifier": "3a7f01"
    text = re.sub(
        r'"identifier":\s*([^\s",}\]]+)',
        lambda m: f'"identifier": "{m.group(1)}"',
        text
    )

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise WatchError("invalid JSON")

    if isinstance(data, dict):
        if "toplevels" not in data:
            raise WatchError("missing toplevels")
        toplevels = data["toplevels"]
    elif isinstance(data, list):
        toplevels = data
    else:
        raise WatchError("expected array or object")

    if not isinstance(toplevels, list):
        raise WatchError("toplevels must be array")

    # Track windows without id per app_id
    no_id_count = {}
    result = []

    for w in toplevels:
        if not isinstance(w, dict):
            raise WatchError("window must be object")

        raw_id = w.get("identifier")
        app_id = w.get("app-id", "") or ""
        title = w.get("title", "") or ""
        focused = bool(w.get("activated", False))
        minimized = bool(w.get("minimized", False))
        maximized = bool(w.get("maximized", False))
        fullscreen = bool(w.get("fullscreen", False))

        if raw_id is not None:
            win_id = str(raw_id)
        else:
            # Generate id
            key = app_id
            if key not in no_id_count:
                no_id_count[key] = 0
            win_id = f"{app_id}#{no_id_count[key]}"
            no_id_count[key] += 1

        result.append({
            "id": win_id,
            "app_id": app_id,
            "title": title,
            "focused": focused,
            "minimized": minimized,
            "maximized": maximized,
            "fullscreen": fullscreen,
        })

    return result


def is_private(win: dict) -> bool:
    app_id = win.get("app_id", "").lower()
    for pa in PRIVATE_APPS:
        if pa.lower() == app_id:
            return True
    title = win.get("title", "")
    if re.search(PRIVATE_TITLE, title):
        return True
    return False


def sanitize(win: dict) -> dict:
    result = dict(win)
    priv = is_private(win)
    result["private"] = priv
    if priv:
        result["title"] = ""
    return result


def diff_windows(prev: list[dict], cur: list[dict]) -> list[dict]:
    events = []

    prev_sanitized = {w["id"]: sanitize(w) for w in prev}
    cur_sanitized = {w["id"]: sanitize(w) for w in cur}

    prev_ids = set(prev_sanitized.keys())
    cur_ids = set(cur_sanitized.keys())

    # Closed: in prev but not in cur (in prev order)
    for w in prev:
        wid = w["id"]
        if wid not in cur_ids:
            s = prev_sanitized[wid]
            events.append({
                "type": "closed",
                "id": wid,
                "app_id": s["app_id"],
                "title": s["title"],
            })

    # Opened: in cur but not in prev (in cur order)
    for w in cur:
        wid = w["id"]
        if wid not in prev_ids:
            s = cur_sanitized[wid]
            events.append({
                "type": "opened",
                "id": wid,
                "app_id": s["app_id"],
                "title": s["title"],
            })

    # Title changed: in both, title differs (in cur order)
    for w in cur:
        wid = w["id"]
        if wid in prev_ids:
            s_cur = cur_sanitized[wid]
            s_prev = prev_sanitized[wid]
            if s_cur["title"] != s_prev["title"]:
                events.append({
                    "type": "title",
                    "id": wid,
                    "app_id": s_cur["app_id"],
                    "title": s_cur["title"],
                    "old_title": s_prev["title"],
                })

    # Focus change
    cur_focused = None
    for w in cur:
        if w.get("focused"):
            cur_focused = w["id"]
            break

    prev_focused = None
    for w in prev:
        if w.get("focused"):
            prev_focused = w["id"]
            break

    if cur_focused != prev_focused and cur_focused is not None:
        s = cur_sanitized[cur_focused]
        events.append({
            "type": "focus",
            "id": cur_focused,
            "app_id": s["app_id"],
            "title": s["title"],
        })

    return events


class WindowWatcher:
    def __init__(self, min_dwell_s: float = 60.0):
        self._min_dwell_s = min_dwell_s
        self._prev_windows = []
        self._prev_time = None
        self._focused_id = None
        self._focused_start = None
        self._last_known = {}  # id -> sanitized window info

    def feed(self, windows: list[dict], now: float) -> list[dict]:
        if self._prev_time is not None and now < self._prev_time:
            raise WatchError("time went backwards")

        events = diff_windows(self._prev_windows, windows)

        # Update last known info for all current windows
        for w in windows:
            self._last_known[w["id"]] = sanitize(w)

        # Track focus sessions
        cur_focused = None
        for w in windows:
            if w.get("focused"):
                cur_focused = w["id"]
                break

        if self._focused_id is not None and cur_focused != self._focused_id:
            # Focus changed; emit session event if dwell was long enough
            if self._focused_start is not None:
                dwell = now - self._focused_start
                if dwell >= self._min_dwell_s:
                    info = self._last_known.get(self._focused_id, {})
                    events.append({
                        "type": "session",
                        "id": self._focused_id,
                        "app_id": info.get("app_id", ""),
                        "title": info.get("title", ""),
                        "seconds": round(dwell),
                    })

        if cur_focused != self._focused_id:
            self._focused_id = cur_focused
            self._focused_start = now if cur_focused else None

        self._prev_windows = windows
        self._prev_time = now

        return events


def memory_text(event: dict, lang: str = "ru") -> str:
    if lang not in ("ru", "en"):
        raise WatchError(f"unsupported lang: {lang}")

    etype = event.get("type")
    app_id = event.get("app_id", "")
    title = event.get("title", "")

    if etype == "opened":
        if lang == "ru":
            if title:
                return f'Открыто окно «{title}» ({app_id})'
            return f"Открыто окно ({app_id})"
        else:
            if title:
                return f'Opened window «{title}» ({app_id})'
            return f"Opened window ({app_id})"

    elif etype == "closed":
        if lang == "ru":
            if title:
                return f'Закрыто окно «{title}» ({app_id})'
            return f"Закрыто окно ({app_id})"
        else:
            if title:
                return f'Closed window «{title}» ({app_id})'
            return f"Closed window ({app_id})"

    elif etype == "session":
        seconds = event.get("seconds", 0)
        m = max(1, round(seconds / 60))
        if lang == "ru":
            if title:
                return f'{app_id}: «{title}» — {m} мин'
            return f"{app_id} — {m} мин"
        else:
            if title:
                return f'{app_id}: «{title}» — {m} min'
            return f"{app_id} — {m} min"

    elif etype in ("title", "focus"):
        return ""

    return ""

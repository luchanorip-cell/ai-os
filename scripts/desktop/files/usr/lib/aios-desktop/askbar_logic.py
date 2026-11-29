"""
Строка ввода на рабочем столе ИИ-ОС: разбор запроса, запуск приложений,
история, геометрия. Только стандартная библиотека.
"""

import re

MAX_LEN = 2000
STOP_WORDS = {"/stop", "/стоп", "стоп", "stop", "остановись", "хватит"}
LAUNCH_VERBS = {"открой", "запусти", "включи", "open", "run", "launch", "start"}
HISTORY_MAX = 50


class AskError(Exception):
    pass


def normalize(text: str) -> str:
    s = text.lower()
    s = s.replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def classify(text: str) -> dict:
    if len(text) > MAX_LEN:
        raise AskError("text too long")

    stripped = text.strip()
    if not stripped:
        return {"kind": "empty", "payload": ""}

    # Normalize for stop word check
    norm = normalize(stripped)
    # Strip trailing punctuation for stop word matching
    stop_check = norm.rstrip("!.").strip()
    if stop_check in STOP_WORDS:
        return {"kind": "stop", "payload": ""}

    if stripped.startswith("/"):
        return {"kind": "command", "payload": stripped}

    # Check for launch verb
    words = norm.split()
    if words and words[0] in LAUNCH_VERBS and len(words) > 1:
        # Find the rest after the first word in original stripped text
        # We need the original text, not normalized
        first_space = None
        for i, ch in enumerate(stripped):
            if ch.isspace():
                first_space = i
                break
        if first_space is not None:
            rest = stripped[first_space:].strip()
            if rest:
                return {"kind": "launch", "payload": rest}

    return {"kind": "ask", "payload": stripped}


def route(kind: str) -> dict:
    if kind == "ask":
        return {"target": "aiosd", "open_panel": True}
    elif kind == "command":
        return {"target": "aiosd", "open_panel": True}
    elif kind == "launch":
        return {"target": "launcher", "open_panel": False}
    elif kind == "stop":
        return {"target": "stop", "open_panel": False}
    elif kind == "empty":
        return {"target": "none", "open_panel": False}
    else:
        raise AskError(f"unknown kind: {kind}")


def _word_score(query_norm: str, field_norm: str) -> int:
    """Score for matching query against a single field value."""
    if not field_norm:
        return 0
    if query_norm == field_norm:
        return 100
    if field_norm.startswith(query_norm):
        return 80
    # Check if query matches start of any word
    # Words split by space, -, _
    words = re.split(r"[\s\-_]", field_norm)
    for w in words:
        if w and w.startswith(query_norm):
            return 60
    if query_norm in field_norm:
        return 40
    return 0


def _keyword_score(query_norm: str, keywords: list[str]) -> int:
    """Score for matching query against keywords list."""
    if not keywords:
        return 0
    best = 0
    for kw in keywords:
        kw_n = normalize(kw) if kw else ""
        if not kw_n:
            continue
        if query_norm == kw_n:
            best = max(best, 30)
        elif kw_n.startswith(query_norm):
            best = max(best, 20)
    return best


def match_apps(query: str, apps: list[dict], limit: int = 5) -> list[str]:
    if limit < 1:
        raise AskError("limit must be >= 1")

    query_norm = normalize(query)
    if not query_norm:
        return []

    scored = []
    for app in apps:
        name_norm = normalize(app.get("name", ""))
        name_ru_norm = normalize(app.get("name_ru", "")) if app.get("name_ru") else ""
        keywords = app.get("keywords", [])

        # Score for name
        name_score = _word_score(query_norm, name_norm)
        # Score for name_ru
        name_ru_score = _word_score(query_norm, name_ru_norm)
        # Score for keywords
        kw_score = _keyword_score(query_norm, keywords)

        # Take maximum of name and name_ru scores
        best_name_score = max(name_score, name_ru_score)
        # Overall score is max of name-based and keyword-based
        score = max(best_name_score, kw_score)

        if score > 0:
            scored.append((score, normalize(app.get("name", "")), app["id"]))

    # Sort by score desc, then by normalized name, then by id
    scored.sort(key=lambda x: (-x[0], x[1], x[2]))

    return [s[2] for s in scored[:limit]]


def askbar_geometry(screen_w: int, screen_h: int, *, width: int = 640,
                    height: int = 48) -> dict:
    if screen_w <= 0 or screen_h <= 0:
        raise AskError("screen dimensions must be > 0")
    w = min(width, screen_w - 32)
    if w < 200:
        raise AskError("screen too narrow for askbar")
    h = height
    x = (screen_w - w) // 2
    y = round(screen_h * 0.18)
    return {"x": x, "y": y, "w": w, "h": h}


class History:
    def __init__(self, items: list[str] | None = None):
        self._items: list[str] = []
        if items:
            for item in items:
                self.add(item)
        self._nav_pos: int | None = None
        self._saved_current: str = ""

    def add(self, text: str) -> None:
        stripped = text.strip()
        if not stripped:
            return
        if self._items and self._items[-1] == stripped:
            # Don't add duplicate of last item
            self._nav_pos = None
            self._saved_current = ""
            return
        self._items.append(stripped)
        if len(self._items) > HISTORY_MAX:
            self._items = self._items[-HISTORY_MAX:]
        self._nav_pos = None
        self._saved_current = ""

    def prev(self, current: str = "") -> str:
        if not self._items:
            return current
        if self._nav_pos is None:
            self._saved_current = current
            self._nav_pos = len(self._items) - 1
        else:
            if self._nav_pos > 0:
                self._nav_pos -= 1
        return self._items[self._nav_pos]

    def next(self) -> str:
        if self._nav_pos is None:
            return ""
        if self._nav_pos < len(self._items) - 1:
            self._nav_pos += 1
            return self._items[self._nav_pos]
        else:
            # Past the end: return saved current and reset
            result = self._saved_current
            self._nav_pos = None
            self._saved_current = ""
            return result

    def items(self) -> list[str]:
        return list(self._items)

"""
Меню «Пуск» ИИ-ОС: разбор .desktop файлов, очистка строки запуска,
группировка по категориям, поиск по нескольким словам, недавние и закреплённые.
Только стандартная библиотека.
"""

import json
import re
import shlex

FIELD_CODES = {"%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "%v", "%m"}

GROUPS = [
    ("internet", "Интернет", ["Network", "WebBrowser", "Email"]),
    ("office", "Офис", ["Office"]),
    ("graphics", "Графика", ["Graphics"]),
    ("media", "Мультимедиа", ["AudioVideo", "Audio", "Video"]),
    ("dev", "Разработка", ["Development"]),
    ("system", "Система", ["System", "Settings"]),
    ("utils", "Стандартные", ["Utility"]),
    ("other", "Другое", []),
]

MAX_PINS = 12


class MenuError(Exception):
    pass


def _get_localized(entries: dict, key: str, lang: str) -> str:
    """Get localized value for key, trying lang, lang base, then bare key."""
    lang_base = lang.split("_")[0] if "_" in lang else lang
    # Try K[lang] first
    localized_key = f"{key}[{lang}]"
    if localized_key in entries:
        return entries[localized_key]
    # Try K[lang_base] if different
    if lang_base != lang:
        localized_key = f"{key}[{lang_base}]"
        if localized_key in entries:
            return entries[localized_key]
    # Try bare key
    return entries.get(key, "")


def parse_desktop(text: str, lang: str = "ru") -> dict | None:
    entries = {}
    in_main = False

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            in_main = stripped == "[Desktop Entry]"
            continue
        if not in_main:
            continue
        if "=" not in stripped:
            continue
        key, _, val = stripped.partition("=")
        key = key.strip()
        val = val.strip()
        entries[key] = val

    if not entries:
        return None

    # Check Type
    if entries.get("Type", "").lower() != "application":
        return None
    # Check NoDisplay/Hidden
    if entries.get("NoDisplay", "").lower() == "true":
        return None
    if entries.get("Hidden", "").lower() == "true":
        return None

    name = _get_localized(entries, "Name", lang)
    exec_val = entries.get("Exec", "")
    if not name or not exec_val:
        return None

    generic = _get_localized(entries, "GenericName", lang)
    comment = _get_localized(entries, "Comment", lang)

    # Categories - split by ;, remove empty
    cats_raw = entries.get("Categories", "")
    categories = [c for c in cats_raw.split(";") if c]

    # Keywords - localized
    keywords_raw = _get_localized(entries, "Keywords", lang)
    keywords = [k for k in keywords_raw.split(";") if k]

    terminal = entries.get("Terminal", "").lower() == "true"
    icon = entries.get("Icon", "")

    return {
        "name": name,
        "generic": generic,
        "comment": comment,
        "exec": exec_val,
        "icon": icon,
        "categories": categories,
        "keywords": keywords,
        "terminal": terminal,
    }


def clean_exec(exec_line: str) -> list[str]:
    if not exec_line.strip():
        raise MenuError("empty exec line")
    try:
        parts = shlex.split(exec_line)
    except ValueError as e:
        raise MenuError(f"shlex error: {e}")

    result = []
    for part in parts:
        # Remove field codes as standalone words
        if part in FIELD_CODES:
            continue
        # Remove field codes embedded in words
        cleaned = part
        for code in FIELD_CODES:
            cleaned = cleaned.replace(code, "")
        # Convert %% to %
        cleaned = cleaned.replace("%%", "%")
        if cleaned:
            result.append(cleaned)

    if not result:
        raise MenuError("empty result after cleaning")
    return result


def group_of(categories: list[str]) -> str:
    cat_set = set(categories)
    for gid, _, group_cats in GROUPS:
        if gid == "other":
            continue
        if cat_set & set(group_cats):
            return gid
    return "other"


def build_menu(apps: dict[str, dict]) -> list[dict]:
    # Group apps
    groups = {}
    for app_id, app in apps.items():
        if app is None:
            continue
        gid = group_of(app.get("categories", []))
        if gid not in groups:
            groups[gid] = []
        groups[gid].append(app_id)

    result = []
    for gid, title, _ in GROUPS:
        if gid in groups:
            app_ids = groups[gid]
            # Sort by name.casefold(), then by id
            app_ids.sort(key=lambda aid: (apps[aid]["name"].casefold(), aid))
            result.append({"id": gid, "title": title, "apps": app_ids})

    return result


def _normalize(s: str) -> str:
    return s.lower().replace("ё", "е").strip()


def _split_words(s: str) -> list[str]:
    """Split by spaces, -, _, ."""
    return re.split(r"[\s\-_.]+", s)


def _starts_word_score(query_word: str, field: str) -> int:
    """Score: does query_word match start of any word in field?"""
    if not field:
        return 0
    field_words = _split_words(field)
    for w in field_words:
        if w and w.startswith(query_word):
            return 1
    return 0


def search(query: str, apps: dict[str, dict]) -> list[str]:
    norm_query = _normalize(query)
    if not norm_query:
        return []

    query_words = norm_query.split()
    if not query_words:
        return []

    scored = []
    for app_id, app in apps.items():
        if app is None:
            continue
        name = _normalize(app.get("name", ""))
        generic = _normalize(app.get("generic", ""))
        keywords = app.get("keywords", [])
        exec_line = app.get("exec", "")

        # Get exec basename
        try:
            exec_parts = clean_exec(exec_line)
            exec_basename = _normalize(exec_parts[0].rsplit("/", 1)[-1]) if exec_parts else ""
        except MenuError:
            exec_basename = ""

        total_score = 0
        all_match = True

        for qw in query_words:
            word_score = 0
            # Name words start: 3
            if _starts_word_score(qw, name):
                word_score = max(word_score, 3)
            # Generic words start: 2
            if _starts_word_score(qw, generic):
                word_score = max(word_score, 2)
            # Keywords start: 2
            for kw in keywords:
                kw_n = _normalize(kw)
                if kw_n and kw_n.startswith(qw):
                    word_score = max(word_score, 2)
                    break
            # Exec basename start: 1
            if exec_basename and exec_basename.startswith(qw):
                word_score = max(word_score, 1)

            if word_score == 0:
                all_match = False
                break
            total_score += word_score

        if all_match and total_score > 0:
            scored.append((total_score, app["name"].casefold(), app_id))

    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    return [s[2] for s in scored]


class RecentApps:
    def __init__(self, limit: int = 8):
        if limit < 1:
            raise MenuError("limit must be >= 1")
        self._limit = limit
        self._items: list[str] = []

    def launch(self, app_id: str) -> None:
        if app_id in self._items:
            self._items.remove(app_id)
        self._items.insert(0, app_id)
        if len(self._items) > self._limit:
            self._items = self._items[:self._limit]

    def forget(self, app_id: str) -> None:
        if app_id in self._items:
            self._items.remove(app_id)

    def items(self) -> list[str]:
        return list(self._items)

    def to_json(self) -> str:
        return json.dumps(self._items)

    @classmethod
    def from_json(cls, text: str, limit: int = 8) -> "RecentApps":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise MenuError("invalid JSON")
        if not isinstance(data, list):
            raise MenuError("JSON must be a list")
        for item in data:
            if not isinstance(item, str):
                raise MenuError("JSON list must contain only strings")
        obj = cls(limit=limit)
        obj._items = data[:limit]
        return obj


def pins_update(pins: list[str], action: str, app_id: str,
                index: int | None = None) -> list[str]:
    result = list(pins)

    if action == "pin":
        if app_id in result:
            return result
        if len(result) >= MAX_PINS:
            raise MenuError(f"max pins is {MAX_PINS}")
        if index is None:
            result.append(app_id)
        else:
            idx = max(0, min(index, len(result)))
            result.insert(idx, app_id)
        return result

    elif action == "unpin":
        if app_id in result:
            result.remove(app_id)
        return result

    elif action == "move":
        if app_id not in result:
            raise MenuError("app not in pins for move")
        if index is None:
            raise MenuError("index required for move")
        result.remove(app_id)
        idx = max(0, min(index, len(result)))
        result.insert(idx, app_id)
        return result

    else:
        raise MenuError(f"unknown action: {action}")

"""
Страница «Память» в настройках ИИ-ОС: фильтр, правка, закрепление,
забывание, экспорт и импорт. Только стандартная библиотека.
"""

import copy
import json
import re

KINDS = ["fact", "preference", "event", "note"]
SOURCES = ["chat", "panel", "askbar", "watcher", "summary", "import"]
MAX_TEXT = 500
DAY = 86400


class MemAdminError(Exception):
    pass


def normalize(text: str) -> str:
    s = text.lower().replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def filter_items(items: list[dict], *, query: str = "", kinds: list[str] | None = None,
                 source: str | None = None, since: float | None = None) -> list[dict]:
    result = []
    nq = normalize(query)

    for item in items:
        if nq and nq not in normalize(item.get("text", "")):
            continue
        if kinds is not None and item.get("kind") not in kinds:
            continue
        if source is not None and item.get("source") != source:
            continue
        if since is not None and item.get("ts", 0) < since:
            continue
        result.append(item)

    # Sort: pinned first, then ts desc, then id desc
    result.sort(key=lambda x: (not x.get("pinned", False), -x.get("ts", 0), -x.get("id", 0)))
    return result


def validate_text(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        raise MemAdminError("text is empty")
    if len(stripped) > MAX_TEXT:
        raise MemAdminError("text too long")
    # Check for control characters (code < 32 except \n, and 127)
    for ch in stripped:
        code = ord(ch)
        if (code < 32 and code != 10) or code == 127:
            raise MemAdminError(f"control character found: {code}")
    return stripped


def apply_action(items: list[dict], action: str, **kw) -> tuple[list[dict], int]:
    result = [dict(item) for item in items]  # shallow copy of each dict
    changed = 0

    if action == "delete":
        ids_to_delete = set(kw.get("ids", []))
        new_result = []
        for item in result:
            if item["id"] in ids_to_delete:
                changed += 1
            else:
                new_result.append(item)
        result = new_result

    elif action == "pin":
        target_id = kw.get("id")
        found = False
        for item in result:
            if item["id"] == target_id:
                found = True
                if not item.get("pinned"):
                    item["pinned"] = True
                    changed = 1
                break
        if not found:
            raise MemAdminError(f"item not found: {target_id}")

    elif action == "unpin":
        target_id = kw.get("id")
        found = False
        for item in result:
            if item["id"] == target_id:
                found = True
                if item.get("pinned"):
                    item["pinned"] = False
                    changed = 1
                break
        if not found:
            raise MemAdminError(f"item not found: {target_id}")

    elif action == "edit":
        target_id = kw.get("id")
        new_text = kw.get("text")
        found = False
        for item in result:
            if item["id"] == target_id:
                found = True
                validated = validate_text(new_text)
                if validated != item["text"]:
                    item["text"] = validated
                    changed = 1
                break
        if not found:
            raise MemAdminError(f"item not found: {target_id}")

    elif action == "forget_older":
        days = kw.get("days")
        now = kw.get("now")
        if days < 1:
            raise MemAdminError("days must be >= 1")
        cutoff = now - days * DAY
        new_result = []
        for item in result:
            if not item.get("pinned") and item.get("ts", 0) < cutoff:
                changed += 1
            else:
                new_result.append(item)
        result = new_result

    else:
        raise MemAdminError(f"unknown action: {action}")

    return result, changed


def export_json(items: list[dict]) -> str:
    sorted_items = sorted(items, key=lambda x: x["id"])
    return json.dumps({"version": 1, "items": sorted_items}, ensure_ascii=False, sort_keys=True)


def import_json(text: str, existing: list[dict], *, now: float) -> tuple[list[dict], dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise MemAdminError("invalid JSON")

    if not isinstance(data, dict) or data.get("version") != 1:
        raise MemAdminError("version must be 1")
    if not isinstance(data.get("items"), list):
        raise MemAdminError("items must be a list")

    # Track existing normalized texts
    seen_texts = set()
    for item in existing:
        seen_texts.add(normalize(item.get("text", "")))

    # Find max existing id
    max_id = max((item["id"] for item in existing), default=0)

    added = []
    skipped = 0
    invalid = 0

    for raw_item in data["items"]:
        if not isinstance(raw_item, dict):
            invalid += 1
            continue
        if "text" not in raw_item:
            invalid += 1
            continue

        raw_text = raw_item.get("text", "")
        try:
            validated_text = validate_text(raw_text)
        except MemAdminError:
            invalid += 1
            continue

        kind = raw_item.get("kind", "note")
        if kind not in KINDS:
            invalid += 1
            continue

        norm_text = normalize(validated_text)
        if norm_text in seen_texts:
            skipped += 1
            continue

        seen_texts.add(norm_text)
        max_id += 1

        ts = raw_item.get("ts")
        if not isinstance(ts, (int, float)):
            ts = now

        new_item = {
            "id": max_id,
            "text": validated_text,
            "kind": kind,
            "source": "import",
            "ts": ts,
            "pinned": bool(raw_item.get("pinned", False)),
        }
        added.append(new_item)

    merged = list(existing) + added
    report = {"added": len(added), "skipped": skipped, "invalid": invalid}
    return merged, report


def stats(items: list[dict], *, now: float) -> dict:
    by_kind = {k: 0 for k in KINDS}
    by_source = {s: 0 for s in SOURCES}
    pinned = 0
    last_7d = 0
    cutoff = now - 7 * DAY

    for item in items:
        kind = item.get("kind")
        if kind in by_kind:
            by_kind[kind] += 1

        source = item.get("source")
        if source in by_source:
            by_source[source] += 1

        if item.get("pinned"):
            pinned += 1

        if item.get("ts", 0) >= cutoff:
            last_7d += 1

    return {
        "total": len(items),
        "pinned": pinned,
        "by_kind": by_kind,
        "by_source": by_source,
        "last_7d": last_7d,
    }

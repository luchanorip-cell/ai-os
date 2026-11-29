"""
Выжимка диалога в простое ИИ-ОС: когда сжимать, промт, запасная выжимка,
слияние, факты для памяти. Только стандартная библиотека.
"""

import re

DEFAULT_CFG = {"idle_s": 300, "min_msgs": 6, "min_interval_s": 1800, "on_battery": False}
SYSTEM_RU = ("Сожми диалог в краткую выжимку: факты о пользователе, решения, незавершённые задачи. "
             "Строки фактов начинай с «Факт:», предпочтений — с «Предпочтение:». Не больше 12 строк.")
SYSTEM_EN = ("Summarize the dialog briefly: facts about the user, decisions, open tasks. "
             "Start fact lines with 'Fact:' and preference lines with 'Preference:'. At most 12 lines.")


class SummaryError(Exception):
    pass


def should_summarize(*, now: float, last_user_ts: float, last_summary_ts: float | None,
                     pending_msgs: int, busy: bool, on_battery: bool,
                     cfg: dict | None = None) -> tuple[bool, str]:
    c = dict(DEFAULT_CFG)
    if cfg:
        c.update(cfg)

    if busy:
        return (False, "занят")
    if pending_msgs < c["min_msgs"]:
        return (False, "мало сообщений")
    if now - last_user_ts < c["idle_s"]:
        return (False, "пользователь активен")
    if last_summary_ts is not None and now - last_summary_ts < c["min_interval_s"]:
        return (False, "недавно")
    if on_battery and not c["on_battery"]:
        return (False, "от батареи")
    return (True, "простой")


def select_messages(history: list[dict], summarized_upto: int,
                    keep_last: int = 4) -> tuple[list[dict], int]:
    if keep_last < 0:
        raise SummaryError("keep_last must be >= 0")

    # Candidates: id > upto, role in user/assistant/tool
    valid_roles = {"user", "assistant", "tool"}
    candidates = [m for m in history if m.get("id", 0) > summarized_upto and m.get("role") in valid_roles]

    if not candidates:
        return ([], summarized_upto)

    # Last keep_last are not included
    if keep_last > 0:
        selected = candidates[:-keep_last]
    else:
        selected = candidates

    if not selected:
        return ([], summarized_upto)

    new_upto = selected[-1]["id"]
    return (selected, new_upto)


def build_prompt(prev_summary: str, msgs: list[dict], *, lang: str = "ru",
                 max_chars: int = 12000) -> list[dict]:
    if lang not in ("ru", "en"):
        raise SummaryError(f"unsupported lang: {lang}")
    if not msgs:
        raise SummaryError("msgs must not be empty")

    system = SYSTEM_RU if lang == "ru" else SYSTEM_EN

    if lang == "ru":
        prev_text = prev_summary if prev_summary else "—"
        head = f"Прежняя выжимка:\n{prev_text}\n\nНовые сообщения:\n"
    else:
        prev_text = prev_summary if prev_summary else "—"
        head = f"Previous summary:\n{prev_text}\n\nNew messages:\n"

    # Build message lines
    lines = []
    for m in msgs:
        role = m.get("role", "")
        content = m.get("content", "").strip()
        lines.append(f"{role}: {content}")

    body = "\n".join(lines)
    text = head + body

    if len(text) > max_chars:
        # Try removing oldest messages
        while len(lines) > 1 and len(head + "\n".join(lines)) > max_chars:
            lines.pop(0)

        text = head + "\n".join(lines)

        if len(text) > max_chars:
            # Truncate
            needed = max_chars - len(head)
            if needed < 10:
                raise SummaryError("max_chars too small")
            body_part = "\n".join(lines)
            truncated = body_part[:max_chars - len(head) - 1] + "…"
            text = head + truncated

    # Check minimum
    base_len = len(head) + 10
    if max_chars < base_len:
        raise SummaryError("max_chars too small")

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]


def extractive_summary(msgs: list[dict], max_items: int = 8) -> str:
    # Get user messages
    user_msgs = [m for m in msgs if m.get("role") == "user"]

    if not user_msgs:
        return ""

    results = []
    seen = set()

    for m in user_msgs:
        content = m.get("content", "").strip()
        if not content:
            continue

        # First sentence (up to first . ! ?)
        sentence_match = re.match(r"^(.*?[.!?])", content)
        if sentence_match:
            sentence = sentence_match.group(1)
        else:
            sentence = content

        # Normalize
        sentence = re.sub(r"\s+", " ", sentence).strip()

        # Truncate to 160 chars
        if len(sentence) > 160:
            sentence = sentence[:160]

        # Check duplicates
        norm = sentence.lower()
        if norm in seen:
            continue
        seen.add(norm)
        results.append(sentence)

    # Take last max_items
    results = results[-max_items:]
    return "\n".join(f"- {r}" for r in results)


def merge_summary(prev: str, new: str, max_chars: int = 4000) -> str:
    if not new:
        return prev

    prev_lines = [l.strip() for l in prev.split("\n") if l.strip()]
    new_lines = [l.strip() for l in new.split("\n") if l.strip()]

    # Deduplicate (case-insensitive, trimmed)
    seen = set()
    merged = []
    for line in prev_lines + new_lines:
        norm = line.lower().strip()
        if norm not in seen:
            seen.add(norm)
            merged.append(line)

    # Truncate from the start if too long
    result = "\n".join(merged)
    while len(result) > max_chars and merged:
        merged.pop(0)
        result = "\n".join(merged)

    return result


def facts_from_summary(text: str) -> list[dict]:
    facts = []
    seen = set()

    # List marker pattern: "- ", "* ", "• ", "1. " etc.
    list_marker = re.compile(r"^(?:[-*•]|\d+\.)\s*")

    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue

        # Remove list markers
        line = list_marker.sub("", line).strip()

        # Check for fact/preference markers
        lower = line.lower()
        if lower.startswith("факт:") or lower.startswith("fact:"):
            # Extract text after the colon
            idx = line.index(":")
            rest = line[idx + 1:].strip()
            if rest:
                norm = f"fact:{rest.lower()}"
                if norm not in seen:
                    seen.add(norm)
                    facts.append({"kind": "fact", "text": rest})
        elif lower.startswith("предпочтение:") or lower.startswith("preference:"):
            idx = line.index(":")
            rest = line[idx + 1:].strip()
            if rest:
                norm = f"preference:{rest.lower()}"
                if norm not in seen:
                    seen.add(norm)
                    facts.append({"kind": "preference", "text": rest})

    return facts

"""Контекст диалога: полная история текущего чата в каждом запросе + скользящая выжимка (rolling summary).

История хранится без системного промпта; результаты инструментов — кратко. Когда оценка токенов
не помещается в бюджет, самые старые реплики (целыми ходами, от реплики пользователя) уходят в выжимку.
"""
from __future__ import annotations

import json

TOOL_KEEP = 500        # символов результата инструмента в истории
CHARS_PER_TOKEN = 3.0  # русский текст в Qwen/GPT-токенайзерах ≈ 2.5–3.5 символа на токен


def est_tokens(msgs: list[dict]) -> int:
    n = 0
    for m in msgs:
        c = m.get("content") or ""
        n += len(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
        if m.get("tool_calls"):
            n += len(json.dumps(m["tool_calls"], ensure_ascii=False))
        n += 12  # служебные токены роли
    return int(n / CHARS_PER_TOKEN) + 1


def compact(msg: dict) -> dict:
    """Результат инструмента в истории — первые TOOL_KEEP символов (полный — в журнале и памяти)."""
    if msg.get("role") == "tool":
        c = str(msg.get("content") or "")
        if len(c) > TOOL_KEEP:
            return dict(msg, content=c[:TOOL_KEEP] + f"… (сокращено, было {len(c)} симв.)")
    return msg


def turn_starts(msgs: list[dict]) -> list[int]:
    return [i for i, m in enumerate(msgs) if m.get("role") == "user"]


def split_to_fit(history: list[dict], budget: int) -> tuple[list[dict], list[dict]]:
    """(старое → в выжимку, остаётся). Режем только по началу хода; последний ход остаётся всегда."""
    if est_tokens(history) <= budget:
        return [], history
    starts = turn_starts(history)
    for s in starts[1:]:
        if est_tokens(history[s:]) <= budget:
            return history[:s], history[s:]
    s = starts[-1] if starts else 0
    return history[:s], history[s:]


def transcript_text(msgs: list[dict], limit: int = 6000) -> str:
    lines = []
    for m in msgs:
        r = m.get("role")
        c = " ".join(str(m.get("content") or "").split())
        if r == "user":
            lines.append(f"Пользователь: {c[:600]}")
        elif r == "assistant":
            if m.get("tool_calls"):
                names = ", ".join((tc.get("function") or {}).get("name", "?") for tc in m["tool_calls"])
                lines.append(f"Ассистент вызвал: {names}" + (f" — {c[:200]}" if c else ""))
            elif c:
                lines.append(f"Ассистент: {c[:600]}")
        elif r == "tool":
            lines.append(f"Результат {m.get('name', 'инструмента')}: {c[:200]}")
    return "\n".join(lines)[-limit:]


def extractive_summary(prev: str, dropped: list[dict], max_chars: int = 1500) -> str:
    """Дешёвая выжимка без модели (для медленной локальной модели): реплики и действия построчно, кратко."""
    lines = []
    for m in dropped:
        r = m.get("role")
        c = " ".join(str(m.get("content") or "").split())
        if r == "user":
            lines.append(f"• Пользователь: {c[:160]}")
        elif r == "assistant" and m.get("tool_calls"):
            names = ", ".join((tc.get("function") or {}).get("name", "?") for tc in m["tool_calls"])
            lines.append(f"• Действия: {names}")
        elif r == "assistant" and c:
            lines.append(f"• Ответ: {c[:160]}")
    text = (prev + "\n" if prev else "") + "\n".join(lines)
    return text[-max_chars:]


SUMMARY_PROMPT = ("Сожми переписку пользователя с ассистентом ИИ-ОС в краткую выжимку (до 120 слов, по-русски): "
                  "факты о пользователе, что установлено и изменено в системе, договорённости и незавершённые задачи. "
                  "Только выжимка, без вступлений.")


def summary_request(prev: str, dropped: list[dict]) -> list[dict]:
    body = (f"Прежняя выжимка:\n{prev}\n\n" if prev else "") + "Новая часть переписки:\n" + transcript_text(dropped)
    return [{"role": "system", "content": SUMMARY_PROMPT}, {"role": "user", "content": body}]


def budget_for(ctx_tokens: int, system_tokens: int, tools_tokens: int, reply_reserve: int = 800) -> int:
    return max(400, ctx_tokens - system_tokens - tools_tokens - reply_reserve)

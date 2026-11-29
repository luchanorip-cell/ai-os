"""Размышления модели отдельно от ответа: <think>…</think> (Qwen3, DeepSeek) и поля reasoning_content /
reasoning OpenAI-совместимых API (llama-server --reasoning-format, 9router, OpenRouter).

Мысли показываются в чате сворачиваемым блоком «Размышления» и НЕ попадают в историю, которая уходит
обратно в модель (там только текст ответа без <think>).
"""
from __future__ import annotations

import re

_THINK = re.compile(r"<think>(.*?)(?:</think>|$)", re.S)
MAX_CHARS = 20000


def split(message: dict | None) -> tuple[str, str]:
    """(мысли, ответ) из message ответа chat/completions."""
    m = message or {}
    parts = []
    for key in ("reasoning_content", "reasoning"):
        v = m.get(key)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
            break
    content = m.get("content") if isinstance(m.get("content"), str) else ""
    for t in _THINK.findall(content or ""):
        if t.strip() and t.strip() not in parts:
            parts.append(t.strip())
    answer = _THINK.sub("", content or "").strip()
    # незакрытый </think> без <think> (шаблон Qwen3 открывает тег сам)
    if "</think>" in answer:
        head, _, answer = answer.partition("</think>")
        if head.strip():
            parts.append(head.strip())
        answer = answer.strip()
    return "\n\n".join(parts)[:MAX_CHARS], answer


def join(chunks: list[str]) -> str:
    """Мысли нескольких шагов одного хода (между вызовами инструментов) — подряд, без повторов."""
    out: list[str] = []
    for c in chunks:
        c = (c or "").strip()
        if c and c not in out:
            out.append(c)
    return "\n\n—\n\n".join(out)[:MAX_CHARS]

"""Вспомогательные функции клиента OpenAI-совместимого чата."""

from __future__ import annotations

from typing import Any


class ChatError(Exception):
    """Некорректная история, запрос или ответ чата."""


DEFAULT_TEMPERATURE = 0.7
DEFAULT_TOP_P = 0.8
_ALLOWED_ROLES = {"system", "user", "assistant"}


def new_history(system: str | None = None) -> list[dict]:
    """Создать историю, при необходимости добавив системное сообщение."""
    if system is None:
        return []
    if not isinstance(system, str):
        raise ChatError("Системное сообщение должно быть строкой или None")
    if not system.strip():
        return []
    return [{"role": "system", "content": system}]


def append_turn(history: list[dict], role: str, content: str) -> list[dict]:
    """Вернуть новый список истории с добавленным сообщением."""
    if not isinstance(history, list):
        raise ChatError("История должна быть списком")
    if not isinstance(role, str) or role not in _ALLOWED_ROLES:
        raise ChatError("Недопустимая роль сообщения")
    if not isinstance(content, str) or not content.strip():
        raise ChatError("Содержимое сообщения должно быть непустой строкой")
    return [*history, {"role": role, "content": content}]


def build_chat_request(
    history: list[dict],
    *,
    model: str,
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = DEFAULT_TOP_P,
    max_tokens: int | None = None,
) -> dict:
    """Собрать словарь тела chat/completions без необязательных полей."""
    if not isinstance(model, str) or not model.strip():
        raise ChatError("Имя модели должно быть непустой строкой")
    if not isinstance(history, list) or not history:
        raise ChatError("История чата не должна быть пустой")
    if max_tokens is not None and (
        isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1
    ):
        raise ChatError("max_tokens должен быть целым числом не меньше 1")
    body = {
        "model": model,
        "messages": history,
        "temperature": temperature,
        "top_p": top_p,
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    return body


def parse_assistant_message(payload: dict) -> str:
    """Извлечь непустой текст первого ответа assistant."""
    try:
        choices = payload["choices"]
        if not isinstance(choices, list) or not choices:
            raise TypeError
        message = choices[0]["message"]
        content = message["content"]
        if not isinstance(content, str) or not content.strip():
            raise TypeError
        return content
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ChatError("Ответ API не содержит непустой текст assistant") from exc


def format_tty(role: str, content: str) -> str:
    """Оформить сообщение для текстового терминала."""
    return f"[{role}] {content}"

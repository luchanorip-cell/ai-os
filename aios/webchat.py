from __future__ import annotations

import html
import json
from typing import Any
from urllib.parse import parse_qs


class WebChatError(Exception):
    """Ошибка разбора запроса или формирования ответа веб-чата."""


def render_index_html(*, title: str = "ИИ-ОС") -> str:
    safe_title = html.escape(title, quote=True)
    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="ru">',
            "<head>",
            '  <meta charset="utf-8">',
            f"  <title>{safe_title}</title>",
            "</head>",
            "<body>",
            "  <h1>ИИ-ОС — чат управления системой</h1>",
            '  <form method="post" action="/chat">',
            '    <textarea name="message" rows="4" cols="60" placeholder="Введите команду или вопрос..."></textarea>',
            '    <button type="submit">Отправить</button>',
            "  </form>",
            "</body>",
            "</html>",
        ]
    )


def parse_user_message(*, body: bytes, content_type: str) -> str:
    if not body:
        raise WebChatError("Пустое тело запроса")
    ct = (content_type or "").split(";", 1)[0].strip().lower()

    if ct == "application/json":
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebChatError("Некорректный JSON") from exc
        if not isinstance(data, dict):
            raise WebChatError("Ожидался JSON-объект")
        msg = data.get("message")
        if not isinstance(msg, str) or not msg.strip():
            raise WebChatError("Поле message должно быть непустой строкой")
        return msg.strip()

    if ct == "application/x-www-form-urlencoded":
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WebChatError("Некорректная кодировка UTF-8") from exc
        parsed = parse_qs(text, keep_blank_values=True)
        values = parsed.get("message")
        if not values or not values[0].strip():
            raise WebChatError("Поле message должно быть непустым")
        return values[0].strip()

    raise WebChatError(f"Неподдерживаемый Content-Type: {content_type!r}")


def handle_request(
    *,
    method: str,
    path: str,
    body: bytes = b"",
    content_type: str = "",
    reply_text: str | None = None,
) -> dict[str, Any]:
    """Вернуть {status: int, headers: dict[str,str], body: bytes}."""
    m = method.upper()
    known_paths = {"/", "/index.html", "/chat"}
    if path not in known_paths:
        return {
            "status": 404,
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "body": json.dumps({"error": "Not Found"}, ensure_ascii=False).encode("utf-8"),
        }

    if path in {"/", "/index.html"}:
        if m != "GET":
            return {
                "status": 405,
                "headers": {"Content-Type": "application/json; charset=utf-8"},
                "body": json.dumps({"error": "Method Not Allowed"}, ensure_ascii=False).encode("utf-8"),
            }
        return {
            "status": 200,
            "headers": {"Content-Type": "text/html; charset=utf-8"},
            "body": render_index_html().encode("utf-8"),
        }

    # path == "/chat"
    if m != "POST":
        return {
            "status": 405,
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "body": json.dumps({"error": "Method Not Allowed"}, ensure_ascii=False).encode("utf-8"),
        }

    user_msg = parse_user_message(body=body, content_type=content_type)
    if reply_text is None:
        return {
            "status": 503,
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "body": json.dumps({"error": "Модель недоступна"}, ensure_ascii=False).encode("utf-8"),
        }

    payload = {"reply": reply_text, "user": user_msg}
    return {
        "status": 200,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    }

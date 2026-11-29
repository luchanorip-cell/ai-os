from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class JournalError(Exception):
    """Ошибка журнала действий или политики подтверждений."""


SECRET_KEYS = frozenset({"api_key", "password", "token", "secret"})
_ALWAYS_CONFIRM_TOOLS = frozenset({"packages", "kmod", "ebpf", "kbuild"})
_FILES_CONFIRM_OPS = frozenset({"write", "delete", "chmod"})


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise JournalError(f"Поле {name} должно быть непустой строкой")
    return value


def redact(value: Any) -> Any:
    """Рекурсивно заменить значения секретных ключей в dict на '***' (копия, исходное не мутировать)."""
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and k.lower() in SECRET_KEYS:
                result[k] = "***"
            else:
                result[k] = redact(v)
        return result
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def make_entry(
    *,
    ts: str,
    session: str,
    tool: str,
    args: Any,
    snapshot_id: str | None,
    exit_code: int | None,
    result: str,
) -> dict[str, Any]:
    _require_non_empty_str(ts, "ts")
    _require_non_empty_str(session, "session")
    _require_non_empty_str(tool, "tool")
    if not isinstance(result, str):
        raise JournalError("Поле result должно быть строкой")
    return {
        "ts": ts,
        "session": session,
        "tool": tool,
        "args": redact(args),
        "snapshot_id": snapshot_id,
        "exit_code": exit_code,
        "result": result,
    }


def format_jsonl(entry: dict[str, Any]) -> str:
    """Одна JSON-строка без лишних пробелов, ensure_ascii=False, без перевода строки в конце."""
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def append_jsonl(path: str | Path, entry: dict[str, Any]) -> None:
    """Дописать format_jsonl(entry) и \\n в файл (создать родителей при необходимости)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = format_jsonl(entry) + "\n"
    with target.open("a", encoding="utf-8") as fh:
        fh.write(line)


def needs_confirmation(tool: str, args: Any = None) -> bool:
    if tool in _ALWAYS_CONFIRM_TOOLS:
        return True
    if tool == "files":
        return isinstance(args, dict) and args.get("op") in _FILES_CONFIRM_OPS
    if tool == "shell":
        return False
    raise JournalError(f"Неизвестный инструмент: {tool!r}")


def apply_confirmation(*, tool: str, allowed_by_policy: bool, confirmed: bool) -> dict[str, Any]:
    """Решение: можно ли выполнять инструмент прямо сейчас."""
    if not allowed_by_policy:
        return {"execute": False, "reason": "Действие запрещено политикой безопасности."}
    if needs_confirmation(tool) and not confirmed:
        return {"execute": False, "reason": "Требуется подтверждение оператора."}
    return {"execute": True, "reason": "Выполнение разрешено."}

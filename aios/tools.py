"""Модуль цикла tool-calling для управления ИИ-ОС через чат."""
from __future__ import annotations

import json

SAFE_TOOLS = frozenset({"shell", "files", "sysctl", "service", "packages"})
LAB_ONLY_TOOLS = frozenset({"kmod", "ebpf", "kbuild"})
_ALL_TOOLS = SAFE_TOOLS | LAB_ONLY_TOOLS


class ToolsError(Exception):
    """Ошибка разбора вызовов инструментов, планирования или цикла tool-calling."""


def _validate_tool(tool: str) -> str:
    if not isinstance(tool, str) or tool not in _ALL_TOOLS:
        raise ToolsError(f"Неизвестный инструмент: {tool!r}")
    return tool


def needs_confirmation(tool: str, args=None) -> bool:
    _validate_tool(tool)
    if tool in LAB_ONLY_TOOLS or tool == "packages":
        return True
    if not isinstance(args, dict):
        return False
    op = args.get("op")
    if tool == "files":
        return op in {"write", "delete", "chmod"}
    if tool == "sysctl":
        return op in {"write", "set"}
    if tool == "service":
        return op in {"start", "stop", "restart"}
    return False


def _is_mutating(tool: str, args=None) -> bool:
    if tool in LAB_ONLY_TOOLS or tool in {"shell", "packages"}:
        return True
    op = args.get("op") if isinstance(args, dict) else None
    if tool == "files" and op in {"read", "list", "stat", "get"}:
        return False
    if tool == "sysctl" and op in {"read", "get"}:
        return False
    if tool == "service" and op in {"status", "list"}:
        return False
    return True


def parse_tool_calls(payload: dict) -> list[dict]:
    if not isinstance(payload, dict):
        raise ToolsError("Ответ модели должен быть словарём")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ToolsError("В ответе модели отсутствует непустой список choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise ToolsError("Элемент choices[0] должен быть словарём")
    message = first.get("message")
    if not isinstance(message, dict):
        raise ToolsError("В choices[0] отсутствует словарь message")

    raw_calls = message.get("tool_calls")
    if raw_calls is None or raw_calls == []:
        return []
    if not isinstance(raw_calls, list):
        raise ToolsError("Поле tool_calls должно быть списком")

    parsed: list[dict] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            raise ToolsError("Элемент tool_calls должен быть словарём")
        call_id = item.get("id")
        fn = item.get("function")
        if not isinstance(call_id, str) or not call_id.strip():
            raise ToolsError("В tool_call отсутствует строковый id")
        if not isinstance(fn, dict):
            raise ToolsError("В tool_call отсутствует объект function")
        name = fn.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ToolsError("В function отсутствует имя инструмента")

        raw_args = fn.get("arguments", {})
        if isinstance(raw_args, dict):
            args_dict = raw_args
        elif isinstance(raw_args, str):
            stripped = raw_args.strip()
            if not stripped:
                args_dict = {}
            else:
                try:
                    args_dict = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ToolsError(f"Некорректный JSON в arguments: {exc}") from exc
                if not isinstance(args_dict, dict):
                    raise ToolsError("Аргументы вызова инструмента должны быть JSON-объектом")
        else:
            raise ToolsError("Поле function.arguments должно быть строкой JSON или словарём")

        parsed.append({"id": call_id, "name": name, "args": args_dict})
    return parsed


def plan_tool(
    tool: str,
    args=None,
    *,
    allowed_by_policy: bool,
    confirmed: bool,
    snapshot_ok: bool,
    lab_available: bool,
    require_snapshot: bool = True,
) -> dict:
    _validate_tool(tool)
    is_lab = tool in LAB_ONLY_TOOLS
    mutating = _is_mutating(tool, args)
    run_in: str | None = ("lab" if lab_available else None) if is_lab else "host"

    if not allowed_by_policy:
        return {
            "execute": False,
            "run_in": run_in,
            "need_snapshot": mutating,
            "reason": f"Вызов инструмента {tool} запрещён политикой безопасности.",
        }

    if is_lab and not lab_available:
        return {
            "execute": False,
            "run_in": None,
            "need_snapshot": mutating,
            "reason": f"Инструмент {tool} разрешён только во вложенной QEMU-лаборатории, которая сейчас недоступна.",
        }

    if mutating and require_snapshot and not snapshot_ok:
        return {
            "execute": False,
            "run_in": run_in,
            "need_snapshot": True,
            "reason": f"Выполнение {tool} заблокировано: перед изменением не удалось создать btrfs-снапшот.",
        }

    if needs_confirmation(tool, args) and not confirmed:
        return {
            "execute": False,
            "run_in": run_in,
            "need_snapshot": mutating,
            "reason": f"Выполнение {tool} требует явного подтверждения пользователя.",
        }

    target_desc = "в лаборатории QEMU" if run_in == "lab" else "на хосте"
    return {
        "execute": True,
        "run_in": run_in,
        "need_snapshot": mutating,
        "reason": f"Инструмент {tool} допущен к выполнению ({target_desc}).",
    }


def format_tool_result(*, call_id: str, name: str, content: str) -> dict:
    if not isinstance(call_id, str) or not call_id.strip():
        raise ToolsError("call_id не должен быть пустым")
    if not isinstance(name, str) or not name.strip():
        raise ToolsError("name не должен быть пустым")
    if not isinstance(content, str):
        raise ToolsError("content должен быть строкой")
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "name": name,
        "content": content,
    }


def run_tool_loop(
    *,
    messages: list[dict],
    fake_model,
    executor,
    confirm,
    snapshot_ok: bool,
    lab_available: bool,
    max_steps: int = 4,
) -> dict:
    if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
        raise ToolsError("max_steps должен быть целым числом >= 1")
    if not isinstance(messages, list):
        raise ToolsError("messages должен быть списком")
    if not callable(fake_model) or not callable(executor) or not callable(confirm):
        raise ToolsError("fake_model, executor и confirm должны быть вызываемыми")

    history = list(messages)
    blocked: list[str] = []
    steps = 0
    last_text = ""

    while steps < max_steps:
        steps += 1
        payload = fake_model(history)
        calls = parse_tool_calls(payload)
        assistant_msg = payload["choices"][0]["message"]
        last_text = assistant_msg.get("content") or ""

        if not calls:
            return {
                "ok": True,
                "text": last_text,
                "steps": steps,
                "blocked": blocked,
            }

        history.append(assistant_msg)
        for call in calls:
            name = call["name"]
            args = call["args"]
            call_id = call["id"]
            if name not in _ALL_TOOLS:
                reason = f"Неизвестный инструмент: {name}."
                blocked.append(name)
                history.append(format_tool_result(call_id=call_id, name=name, content=reason))
                continue

            confirmed = bool(confirm(name, args))
            plan = plan_tool(
                name,
                args,
                allowed_by_policy=True,
                confirmed=confirmed,
                snapshot_ok=snapshot_ok,
                lab_available=lab_available,
            )
            if plan["execute"]:
                output = str(executor(name, args))
                history.append(format_tool_result(call_id=call_id, name=name, content=output))
            else:
                blocked.append(name)
                history.append(format_tool_result(call_id=call_id, name=name, content=plan["reason"]))

    return {
        "ok": True,
        "text": last_text,
        "steps": steps,
        "blocked": blocked,
    }

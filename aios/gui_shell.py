from __future__ import annotations

from copy import deepcopy
from typing import Any


class GuiShellError(Exception):
    """Ошибка протокола или конфигурации графической оболочки ИИ-ОС."""


REQUEST_TYPES = frozenset({"chat", "confirm", "snapshots_list", "rollback"})
EVENT_TYPES = frozenset({"message", "action", "confirm_prompt", "snapshots", "error"})
COMPOSITORS = frozenset({"cage", "weston"})

_ALWAYS_CONFIRM_TOOLS = frozenset({"packages", "kmod", "ebpf", "kbuild"})
_FILES_CONFIRM_OPS = frozenset({"write", "delete", "chmod"})
_MESSAGE_ROLES = frozenset({"system", "user", "assistant"})


def _require_non_empty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuiShellError(f"Поле {name} должно быть непустой строкой")
    return value


def needs_confirmation(tool: str, args: Any = None) -> bool:
    if tool in _ALWAYS_CONFIRM_TOOLS:
        return True
    if tool == "files":
        return isinstance(args, dict) and args.get("op") in _FILES_CONFIRM_OPS
    if tool == "shell":
        return False
    raise GuiShellError(f"Неизвестный инструмент: {tool!r}")


def encode_request(kind: str, **fields: Any) -> dict[str, Any]:
    if kind not in REQUEST_TYPES:
        raise GuiShellError(f"Неизвестный тип запроса: {kind!r}")

    if kind == "chat":
        content = fields.get("content")
        if not isinstance(content, str) or not content.strip():
            raise GuiShellError("Поле content должно быть непустой строкой")
        return {"type": "chat", "content": content.strip()}

    if kind == "confirm":
        action_id = _require_non_empty_str(fields.get("action_id"), "action_id")
        accepted = fields.get("accepted")
        if not isinstance(accepted, bool):
            raise GuiShellError("Поле accepted должно иметь тип bool")
        return {"type": "confirm", "action_id": action_id, "accepted": accepted}

    if kind == "snapshots_list":
        return {"type": "snapshots_list"}

    # kind == "rollback"
    name = _require_non_empty_str(fields.get("name"), "name")
    return {"type": "rollback", "name": name}


def parse_event(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise GuiShellError("Событие должно быть словарём")

    ev_type = payload.get("type")
    if ev_type not in EVENT_TYPES:
        raise GuiShellError(f"Неизвестный тип события: {ev_type!r}")

    if ev_type == "message":
        role = payload.get("role")
        if role not in _MESSAGE_ROLES:
            raise GuiShellError(f"Некорректная роль сообщения: {role!r}")
        content = _require_non_empty_str(payload.get("content"), "content")
        return {"type": "message", "role": role, "content": content}

    if ev_type == "action":
        action_id = _require_non_empty_str(payload.get("action_id"), "action_id")
        tool = _require_non_empty_str(payload.get("tool"), "tool")
        summary = _require_non_empty_str(payload.get("summary"), "summary")
        needs_confirm = payload.get("needs_confirm")
        if not isinstance(needs_confirm, bool):
            raise GuiShellError("Поле needs_confirm должно иметь тип bool")
        return {
            "type": "action",
            "action_id": action_id,
            "tool": tool,
            "summary": summary,
            "needs_confirm": needs_confirm,
        }

    if ev_type == "confirm_prompt":
        action_id = _require_non_empty_str(payload.get("action_id"), "action_id")
        tool = _require_non_empty_str(payload.get("tool"), "tool")
        summary = _require_non_empty_str(payload.get("summary"), "summary")
        return {
            "type": "confirm_prompt",
            "action_id": action_id,
            "tool": tool,
            "summary": summary,
        }

    if ev_type == "snapshots":
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise GuiShellError("Поле items должно быть списком")
        items: list[dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise GuiShellError("Элемент snapshots должен быть словарём")
            _require_non_empty_str(item.get("name"), "name")
            items.append(deepcopy(item))
        return {"type": "snapshots", "items": items}

    # ev_type == "error"
    message = _require_non_empty_str(payload.get("message"), "message")
    return {"type": "error", "message": message}


def render_message(event: dict[str, Any]) -> str:
    if not isinstance(event, dict) or event.get("type") != "message":
        raise GuiShellError("Ожидалось событие типа 'message'")
    parsed = parse_event(event)
    return f"[{parsed['role']}] {parsed['content']}"


def render_confirm_prompt(event: dict[str, Any]) -> str:
    if not isinstance(event, dict):
        raise GuiShellError("Событие должно быть словарём")
    ev_type = event.get("type")
    if ev_type == "confirm_prompt":
        parsed = parse_event(event)
    elif ev_type == "action":
        parsed = parse_event(event)
        if not parsed["needs_confirm"]:
            raise GuiShellError("Событие action не требует подтверждения")
    else:
        raise GuiShellError("Ожидалось событие 'confirm_prompt' или 'action' с needs_confirm=True")

    return (
        f"Требуется подтверждение действия ({parsed['tool']}): {parsed['summary']}. "
        "Подтвердить выполнение? (да / нет)"
    )


def render_snapshots(items: list[dict[str, Any]]) -> str:
    if not isinstance(items, list):
        raise GuiShellError("items должен быть списком")
    if not items:
        return "Снимков btrfs пока нет. Откат недоступен."

    lines = ["Доступные снимки btrfs (возможен откат к выбранному состоянию):"]
    for item in items:
        if not isinstance(item, dict):
            raise GuiShellError("Элемент снимка должен быть словарём")
        name = _require_non_empty_str(item.get("name"), "name")
        lines.append(f"- {name}")
    return "\n".join(lines)


def render_kiosk_command(*, compositor: str, app: str) -> list[str]:
    if compositor not in COMPOSITORS:
        raise GuiShellError(f"Неизвестный композитор: {compositor!r}")
    _require_non_empty_str(app, "app")

    if compositor == "cage":
        return ["cage", "-s", "--", app]
    return ["weston", "--shell=kiosk", "--", app]


def render_weston_ini(*, app: str) -> str:
    _require_non_empty_str(app, "app")
    return "\n".join(
        [
            "[core]",
            "shell=kiosk-shell.so",
            "",
            "[autolaunch]",
            f"path={app}",
            "",
        ]
    )


def render_autostart_unit(*, compositor: str, app: str) -> str:
    cmd = render_kiosk_command(compositor=compositor, app=app)
    exec_start = " ".join(cmd)
    return "\n".join(
        [
            "[Unit]",
            "Description=AIOS Kiosk GUI Shell",
            "After=graphical.target",
            "",
            "[Service]",
            "Type=simple",
            f"ExecStart={exec_start}",
            "Restart=on-failure",
            "",
            "[Install]",
            "WantedBy=graphical.target",
            "",
        ]
    )

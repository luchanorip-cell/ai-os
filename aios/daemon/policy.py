"""Политика допуска инструментов системного демона."""

from __future__ import annotations


SAFE_TOOLS: frozenset[str] = frozenset({"shell", "packages", "files"})
LAB_ONLY_TOOLS: frozenset[str] = frozenset({"kmod", "ebpf", "kbuild"})


def classify_tool(name: str) -> str:
    """Классифицировать имя инструмента без его нормализации."""
    if name in SAFE_TOOLS:
        return "safe"
    if name in LAB_ONLY_TOOLS:
        return "lab_only"
    return "unknown"


def _snapshot_blocks(*, snapshots_enabled: bool, require_success: bool, last_snapshot_ok: bool) -> bool:
    return bool(snapshots_enabled and require_success and not last_snapshot_ok)


def plan_action(
    tool: str,
    *,
    lab_available: bool,
    snapshots_enabled: bool,
    require_success: bool,
    last_snapshot_ok: bool,
) -> dict:
    """Вернуть план и причину без выполнения системного действия."""
    kind = classify_tool(tool)
    if kind == "unknown":
        return {
            "allowed": False,
            "run_in": None,
            "need_snapshot": False,
            "reason": "Неизвестный инструмент запрещён.",
        }

    if kind == "safe":
        if _snapshot_blocks(
            snapshots_enabled=snapshots_enabled,
            require_success=require_success,
            last_snapshot_ok=last_snapshot_ok,
        ):
            return {
                "allowed": False,
                "run_in": "host",
                "need_snapshot": True,
                "reason": "Действие на основной системе запрещено: обязательный снапшот не создан успешно.",
            }
        return {
            "allowed": True,
            "run_in": "host",
            "need_snapshot": True,
            "reason": "Инструмент разрешён на основной системе; перед действием нужен снапшот.",
        }

    if not lab_available:
        return {
            "allowed": False,
            "run_in": None,
            "need_snapshot": True,
            "reason": "Лаборатория QEMU недоступна; выполнять этот инструмент на хосте запрещено.",
        }
    if _snapshot_blocks(
        snapshots_enabled=snapshots_enabled,
        require_success=require_success,
        last_snapshot_ok=last_snapshot_ok,
    ):
        return {
            "allowed": False,
            "run_in": "lab",
            "need_snapshot": True,
            "reason": "Инструмент предназначен только для лаборатории, но обязательный снапшот не создан успешно.",
        }
    return {
        "allowed": True,
        "run_in": "lab",
        "need_snapshot": True,
        "reason": "Инструмент разрешён только во вложенной QEMU-лаборатории; перед действием нужен снапшот.",
    }

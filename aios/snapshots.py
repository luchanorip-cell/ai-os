"""Планирование снимков btrfs и политики отката."""

from __future__ import annotations

import re
from datetime import datetime


def snapshot_name(prefix: str, when: datetime, reason: str) -> str:
    """Сформировать стабильное имя снимка с очищенным slug."""
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("prefix должен быть непустой строкой")
    if not isinstance(when, datetime):
        raise ValueError("when должен быть datetime")
    if not isinstance(reason, str):
        raise ValueError("reason должен быть строкой")
    slug = re.sub(r"[^a-z0-9]", "-", reason.lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug:
        slug = "change"
    slug = slug[:32].rstrip("-") or "change"
    return f"{prefix}-{when:%Y%m%d}-{when:%H%M%S}-{slug}"


def build_snapshot_commands(*, subvolume: str, snapshot_dir: str, name: str) -> list[list[str]]:
    """Построить две argv-команды создания read-only btrfs-снимка."""
    for value, label in ((subvolume, "subvolume"), (snapshot_dir, "snapshot_dir"), (name, "name")):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{label} должен быть непустой строкой")
    destination = f"{snapshot_dir.rstrip('/')}/{name}"
    return [
        ["mkdir", "-p", snapshot_dir],
        ["btrfs", "subvolume", "snapshot", "-r", subvolume, destination],
    ]


def parse_subvolume_list(text: str) -> list[dict]:
    """Разобрать строки `btrfs subvolume list`, пропуская заголовки/пустые строки."""
    if not isinstance(text, str):
        raise ValueError("Вывод subvolume list должен быть строкой")
    pattern = re.compile(r"^ID\s+(\d+)\s+gen\s+(\d+)\s+top\s+level\s+(\d+)\s+path\s+(.+?)\s*$")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line or not line.startswith("ID "):
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError(f"Некорректная строка subvolume list: {line!r}")
        rows.append(
            {
                "id": int(match.group(1)),
                "gen": int(match.group(2)),
                "top_level": int(match.group(3)),
                "path": match.group(4),
            }
        )
    return rows


def grub_rootflags(subvol: str) -> str:
    """Сформировать kernel-параметр выбора btrfs subvolume."""
    if not isinstance(subvol, str) or not subvol:
        raise ValueError("subvol должен быть непустой строкой")
    return f"rootflags=subvol={subvol}"


def should_block_mutation(*, enabled: bool, require_success: bool, last_snapshot_ok: bool) -> bool:
    """Запретить мутацию только при обязательном неудачном снимке."""
    return bool(enabled and require_success and not last_snapshot_ok)

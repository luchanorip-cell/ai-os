from __future__ import annotations

import re
from typing import Any


class AptError(Exception):
    """Ошибка валидации пакетов или планирования установки через apt."""


PACKAGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9.+-]*$")


def validate_packages(packages: list[str]) -> list[str]:
    """Вернуть копию списка, если все имена годны; иначе AptError."""
    if not isinstance(packages, list) or not packages:
        raise AptError("Список пакетов не может быть пустым")
    seen: set[str] = set()
    result: list[str] = []
    for pkg in packages:
        if not isinstance(pkg, str) or not PACKAGE_NAME_RE.match(pkg):
            raise AptError(f"Некорректное имя пакета: {pkg!r}")
        if pkg in seen:
            raise AptError(f"Дубликат имени пакета: {pkg!r}")
        seen.add(pkg)
        result.append(pkg)
    return result


def plan_apt_install(
    packages: list[str],
    *,
    snapshot_enabled: bool,
    require_success: bool,
    snapshot_ok: bool,
    snapshot_dir: str = "/.snapshots",
    prefix: str = "aios",
    before_name: str = "pre-apt",
    after_name: str = "post-apt",
) -> dict[str, Any]:
    """План: {execute: bool, reason: str, steps: list[dict]}."""
    validated = validate_packages(packages)

    if snapshot_enabled:
        for field_name, val in (
            ("snapshot_dir", snapshot_dir),
            ("prefix", prefix),
            ("before_name", before_name),
            ("after_name", after_name),
        ):
            if not isinstance(val, str) or not val.strip():
                raise AptError(f"Поле {field_name} не может быть пустым при включённых снапшотах")

    if snapshot_enabled and require_success and not snapshot_ok:
        return {
            "execute": False,
            "reason": "Нельзя устанавливать пакеты без успешного предварительного снимка btrfs.",
            "steps": [],
        }

    if not snapshot_enabled:
        return {
            "execute": True,
            "reason": "Снапшоты отключены, запланирована установка пакетов.",
            "steps": [
                {"kind": "apt_update", "argv": ["apt-get", "update"]},
                {
                    "kind": "apt_install",
                    "argv": ["apt-get", "-y", "--no-install-recommends", "install", *validated],
                },
            ],
        }

    base = snapshot_dir.rstrip("/")
    before_path = f"{base}/{prefix}-{before_name}"
    after_path = f"{base}/{prefix}-{after_name}"
    return {
        "execute": True,
        "reason": "Запланирована установка пакетов со снимками btrfs до и после.",
        "steps": [
            {
                "kind": "snapshot_before",
                "argv": ["btrfs", "subvolume", "snapshot", "-r", "/", before_path],
            },
            {"kind": "apt_update", "argv": ["apt-get", "update"]},
            {
                "kind": "apt_install",
                "argv": ["apt-get", "-y", "--no-install-recommends", "install", *validated],
            },
            {
                "kind": "snapshot_after",
                "argv": ["btrfs", "subvolume", "snapshot", "-r", "/", after_path],
            },
        ],
    }

"""Пакетный механизм образа ИИ-ОС на базе apk/sysroot со снапшотами btrfs."""
from __future__ import annotations

import re

SYSROOT = "/aios/sysroot"
SYSROOT_SUBVOL = "@sysroot"
NAME_RE = r"^[a-z0-9.+-]+$"

_NAME_PATTERN = re.compile(r"\A[a-z0-9.+-]+\Z")


class PackageError(Exception):
    """Ошибка проверки имён пакетов или планирования установки в sysroot."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PackageError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def validate_packages(names: list[str]) -> list[str]:
    if not isinstance(names, list) or not names:
        raise PackageError("Список пакетов не должен быть пустым")
    validated: list[str] = []
    for name in names:
        if not isinstance(name, str) or not _NAME_PATTERN.match(name):
            raise PackageError(f"Недопустимое имя пакета: {name!r}")
        validated.append(name)
    return validated


def plan_sysroot_setup(*, top: str, sysroot: str = SYSROOT) -> list[list[str]]:
    top_clean = _require_non_empty(top, "top").rstrip("/")
    sysroot_clean = _require_non_empty(sysroot, "sysroot").rstrip("/") or "/"
    subvol_path = f"{top_clean}/{SYSROOT_SUBVOL}" if top_clean else f"/{SYSROOT_SUBVOL}"
    return [
        ["btrfs", "subvolume", "create", subvol_path],
        ["mkdir", "-p", sysroot_clean],
        ["mount", "-o", f"subvol={SYSROOT_SUBVOL}", "DEVICE", sysroot_clean],
    ]


def render_apk_repositories(*, mirror: str, version: str = "v3.21") -> str:
    mirror_clean = _require_non_empty(mirror, "mirror").rstrip("/")
    version_clean = _require_non_empty(version, "version")
    return f"{mirror_clean}/{version_clean}/main\n{mirror_clean}/{version_clean}/community\n"


def plan_apk_install(
    *,
    packages: list[str],
    sysroot: str = SYSROOT,
    snapshot_dir: str,
    prefix: str,
    before_name: str,
    after_name: str,
    snapshot_enabled: bool,
    require_success: bool,
    snapshot_ok: bool,
) -> dict:
    pkgs = validate_packages(packages)
    sysroot_clean = _require_non_empty(sysroot, "sysroot").rstrip("/") or "/"

    if snapshot_enabled:
        sdir = _require_non_empty(snapshot_dir, "snapshot_dir").rstrip("/") or "/"
        pref = _require_non_empty(prefix, "prefix")
        bname = _require_non_empty(before_name, "before_name")
        aname = _require_non_empty(after_name, "after_name")

        if require_success and not snapshot_ok:
            return {
                "execute": False,
                "steps": [],
                "reason": "Установка пакетов заблокирована: не удалось подготовить обязательный снапшот btrfs.",
            }

    apk_update = {
        "kind": "apk_update",
        "argv": ["apk", "--root", sysroot_clean, "update"],
    }
    apk_install = {
        "kind": "apk_install",
        "argv": ["apk", "--root", sysroot_clean, "add", *pkgs],
    }

    if not snapshot_enabled:
        return {
            "execute": True,
            "steps": [apk_update, apk_install],
            "reason": "Установка пакетов в sysroot запланирована без снапшотов.",
        }

    snap_before = {
        "kind": "snapshot_before",
        "argv": [
            "btrfs",
            "subvolume",
            "snapshot",
            "-r",
            "/aios",
            f"{sdir}/{pref}-{bname}",
        ],
    }
    snap_after = {
        "kind": "snapshot_after",
        "argv": [
            "btrfs",
            "subvolume",
            "snapshot",
            "-r",
            "/aios",
            f"{sdir}/{pref}-{aname}",
        ],
    }
    return {
        "execute": True,
        "steps": [snap_before, apk_update, apk_install, snap_after],
        "reason": "Запланирована установка пакетов в sysroot со снапшотами до и после.",
    }

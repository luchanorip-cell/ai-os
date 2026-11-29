"""Модуль статического git и A/B-обновления BOOTX64.EFI в образе ИИ-ОС."""
from __future__ import annotations

import re

DEPLOY_KEY_PATH = "/aios/etc/ssh/deploy_key"
ESP_BOOT_DIR = "/boot/efi/EFI/BOOT"
CURRENT_EFI = "BOOTX64.EFI"
NEXT_EFI = "BOOTX64-NEXT.EFI"
PREV_EFI = "BOOTX64-PREV.EFI"

_BOOT_ENTRY_RE = re.compile(r"^Boot([0-9A-Fa-f]{4})(\*?)\s+(.+?)\s*$")


class GitImageError(Exception):
    """Ошибка планирования git в образе или A/B-обновления EFI."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GitImageError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def plan_build_static_git(*, src: str, prefix: str, jobs: int = 4) -> list[list[str]]:
    src_clean = _require_non_empty(src, "src").rstrip("/") or "/"
    prefix_clean = _require_non_empty(prefix, "prefix").rstrip("/") or "/"
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        raise GitImageError("Параметр jobs должен быть целым числом >= 1")

    return [
        [
            "make",
            "-C",
            src_clean,
            f"-j{jobs}",
            "NO_GETTEXT=1",
            "NO_TCLTK=1",
            "CFLAGS=-O2 -static",
            "LDFLAGS=-static",
            f"prefix={prefix_clean}",
            "all",
        ],
        [
            "make",
            "-C",
            src_clean,
            "NO_GETTEXT=1",
            "NO_TCLTK=1",
            f"prefix={prefix_clean}",
            "install",
        ],
    ]


def plan_initramfs_git(*, prefix: str, staging_dir: str) -> list[list[str]]:
    prefix_clean = _require_non_empty(prefix, "prefix").rstrip("/") or "/"
    staging_clean = _require_non_empty(staging_dir, "staging_dir").rstrip("/") or "/"
    target_dir = f"{staging_clean}/usr/bin"
    target_bin = f"{target_dir}/git"
    return [
        ["mkdir", "-p", target_dir],
        ["cp", "-f", f"{prefix_clean}/bin/git", target_bin],
        ["chmod", "0755", target_bin],
    ]


def ssh_command(*, key_path: str = DEPLOY_KEY_PATH) -> list[str]:
    key = _require_non_empty(key_path, "key_path")
    return [
        "ssh",
        "-i",
        key,
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]


def plan_efi_ab_stage(*, esp_dir: str, new_efi: str) -> list[list[str]]:
    esp = _require_non_empty(esp_dir, "esp_dir").rstrip("/") or "/"
    new_path = _require_non_empty(new_efi, "new_efi")
    return [
        ["cp", "-f", f"{esp}/{CURRENT_EFI}", f"{esp}/{PREV_EFI}"],
        ["cp", "-f", new_path, f"{esp}/{NEXT_EFI}"],
    ]


def plan_efi_ab_commit(*, esp_dir: str) -> list[list[str]]:
    esp = _require_non_empty(esp_dir, "esp_dir").rstrip("/") or "/"
    return [["cp", "-f", f"{esp}/{NEXT_EFI}", f"{esp}/{CURRENT_EFI}"]]


def plan_efi_ab_rollback(*, esp_dir: str) -> list[list[str]]:
    esp = _require_non_empty(esp_dir, "esp_dir").rstrip("/") or "/"
    return [["cp", "-f", f"{esp}/{PREV_EFI}", f"{esp}/{CURRENT_EFI}"]]


def plan_bootnext(*, entry_id: str) -> list[list[str]]:
    eid = _require_non_empty(entry_id, "entry_id")
    return [["efibootmgr", "--bootnext", eid]]


def parse_efibootmgr(text: str) -> list[dict]:
    if not isinstance(text, str):
        raise GitImageError("Вывод efibootmgr должен быть строкой")
    entries: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _BOOT_ENTRY_RE.match(line)
        if not match:
            continue
        entries.append(
            {
                "id": match.group(1).upper(),
                "name": match.group(3).strip(),
                "current": match.group(2) == "*",
            }
        )
    return entries


def run_firmware_update(*, staged: bool, healthcheck) -> dict:
    if not callable(healthcheck):
        raise GitImageError("healthcheck должен быть вызываемым")
    if not staged:
        return {
            "ok": False,
            "action": "skip",
            "rolled_back": False,
            "reason": "Обновление прошивки пропущено: новый BOOTX64-NEXT.EFI не подготовлен.",
        }
    try:
        health = healthcheck()
    except Exception as exc:
        return {
            "ok": False,
            "action": "rollback",
            "rolled_back": True,
            "reason": f"Исключение при проверке healthcheck: {exc}. Требуется откат.",
        }

    if isinstance(health, dict) and health.get("ok") is True:
        return {
            "ok": True,
            "action": "commit",
            "rolled_back": False,
            "reason": "Проверка здоровья пройдена, новый образ BOOTX64.EFI подтверждён.",
        }

    status = health.get("status") if isinstance(health, dict) else "unhealthy"
    return {
        "ok": False,
        "action": "rollback",
        "rolled_back": True,
        "reason": f"Проверка здоровья не пройдена ({status}), выполняется откат на предыдущий образ.",
    }

"""Модуль подписи BOOTX64.EFI (sbsign/shim) и настройки Secure Boot в Hyper-V."""
from __future__ import annotations

import os
from pathlib import Path

FORBIDDEN_KEY_DIRS = frozenset({".git", "queue", "scripts", "aios", "docs"})


class SecureBootError(Exception):
    """Ошибка проверки каталога ключей или планирования Secure Boot."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SecureBootError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def assert_keys_outside_repo(*, keys_dir: str, repo_root: str) -> None:
    keys_clean = _require_non_empty(keys_dir, "keys_dir")
    repo_clean = _require_non_empty(repo_root, "repo_root")

    keys_abs = os.path.abspath(keys_clean)
    repo_abs = os.path.abspath(repo_clean)

    if keys_abs == repo_abs:
        raise SecureBootError("Каталог ключей не может совпадать с корнем репозитория")

    try:
        inside_repo = os.path.commonpath([keys_abs, repo_abs]) == repo_abs
    except ValueError:
        inside_repo = False

    if inside_repo:
        rel_parts = Path(os.path.relpath(keys_abs, repo_abs)).parts
        for part in rel_parts:
            if part in FORBIDDEN_KEY_DIRS:
                raise SecureBootError(
                    f"Каталог ключей не может находиться внутри запрещённого каталога {part}"
                )
        raise SecureBootError("Каталог ключей должен находиться за пределами репозитория git")

    if ".git" in Path(keys_abs).parts:
        raise SecureBootError("Каталог ключей не может находиться внутри .git")


def plan_create_keys(*, keys_dir: str, cn: str = "AIOS Secure Boot") -> list[list[str]]:
    kdir = _require_non_empty(keys_dir, "keys_dir").rstrip("/") or "/"
    cn_clean = _require_non_empty(cn, "cn")
    if ".git" in Path(os.path.abspath(kdir)).parts:
        raise SecureBootError("Каталог ключей не может находиться внутри .git")

    return [
        ["mkdir", "-p", kdir],
        ["chmod", "0700", kdir],
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            f"{kdir}/DB.key",
            "-new",
            "-x509",
            "-sha256",
            "-days",
            "3650",
            "-subj",
            f"/CN={cn_clean}/",
            "-out",
            f"{kdir}/DB.crt",
        ],
        [
            "openssl",
            "x509",
            "-in",
            f"{kdir}/DB.crt",
            "-outform",
            "DER",
            "-out",
            f"{kdir}/DB.cer",
        ],
    ]


def plan_sbsign(*, efi: str, key: str, cert: str, output: str) -> list[list[str]]:
    efi_clean = _require_non_empty(efi, "efi")
    key_clean = _require_non_empty(key, "key")
    cert_clean = _require_non_empty(cert, "cert")
    output_clean = _require_non_empty(output, "output")
    return [
        [
            "sbsign",
            "--key",
            key_clean,
            "--cert",
            cert_clean,
            "--output",
            output_clean,
            efi_clean,
        ]
    ]


def plan_shim_files(*, staging_dir: str, signed_efi: str, shim: str) -> list[list[str]]:
    staging = _require_non_empty(staging_dir, "staging_dir").rstrip("/") or "/"
    signed = _require_non_empty(signed_efi, "signed_efi")
    shim_path = _require_non_empty(shim, "shim")
    boot_dir = f"{staging}/EFI/BOOT"
    return [
        ["mkdir", "-p", boot_dir],
        ["cp", "-f", shim_path, f"{boot_dir}/BOOTX64.EFI"],
        ["cp", "-f", signed, f"{boot_dir}/grubx64.efi"],
    ]


def render_hyperv_sb_script(*, vm_name: str = "aios-boot", keys_dir: str) -> str:
    vm = _require_non_empty(vm_name, "vm_name")
    kdir = _require_non_empty(keys_dir, "keys_dir")
    return (
        "# Настройка Secure Boot для ВМ Hyper-V (ключи берутся вне репозитория)\n"
        "param(\n"
        f'    [string]$VmName = "{vm}",\n'
        f'    [string]$KeysDir = "{kdir}"\n'
        ")\n\n"
        '$ErrorActionPreference = "Stop"\n'
        '$CertPath = Join-Path $KeysDir "DB.cer"\n'
        "if (-not (Test-Path $CertPath)) {\n"
        '    throw "Не найден сертификат Secure Boot: $CertPath"\n'
        "}\n\n"
        'Set-VMFirmware -VMName $VmName -EnableSecureBoot On -SecureBootTemplate "MicrosoftUEFICertificateAuthority"\n'
        'Write-Host "Secure Boot настроен для $VmName с каталогом ключей $KeysDir"\n'
    )


def render_keys_readme(*, keys_dir: str) -> str:
    kdir = _require_non_empty(keys_dir, "keys_dir")
    return (
        "# Ключи Secure Boot ИИ-ОС\n\n"
        f"Ключи и сертификаты для подписи EFI хранятся строго вне git-репозитория: `{kdir}`.\n\n"
        "Правила безопасности:\n"
        "- Категорически запрещено добавлять приватные ключи (*.key, *.pem) в git и коммитить их в репозиторий.\n"
        "- Храните резервную копию ключей на защищённом носителе с правами доступа 0700.\n"
    )

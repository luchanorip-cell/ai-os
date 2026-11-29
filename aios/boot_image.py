from __future__ import annotations

import re

KERNEL_SERIES = "6.18"

REQUIRED_KCONFIG: dict[str, str] = {
    "CONFIG_BTRFS_FS": "y",
    "CONFIG_EFI": "y",
    "CONFIG_EFI_STUB": "y",
    "CONFIG_EFI_PARTITION": "y",
    "CONFIG_VFAT_FS": "y",
    "CONFIG_VIRTIO": "y",
    "CONFIG_VIRTIO_PCI": "y",
    "CONFIG_VIRTIO_BLK": "y",
    "CONFIG_VIRTIO_NET": "y",
    "CONFIG_HYPERV": "y",
    "CONFIG_HYPERV_STORAGE": "y",
    "CONFIG_HYPERV_NET": "y",
    "CONFIG_VIRTUALIZATION": "y",
    "CONFIG_KVM": "y",
    "CONFIG_KVM_INTEL": "y",
    "CONFIG_KVM_AMD": "y",
}

_KCONFIG_KEY_RE = re.compile(r"^CONFIG_[A-Z0-9_]+$")
_KCONFIG_NOT_SET_RE = re.compile(r"^#\s*(CONFIG_[A-Z0-9_]+)\s+is not set\s*$")
_KERNEL_VERSION_RE = re.compile(r"^6\.18(\.\d+)?$")
_HYPERV_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


class BootImageError(Exception):
    """Ошибка генерации или проверки загрузочного образа ИИ-ОС."""


def _validate_kconfig_pair(key: str, value: str) -> None:
    if not isinstance(key, str) or not _KCONFIG_KEY_RE.match(key):
        raise BootImageError(f"Некорректный ключ kconfig: {key!r}")
    if not isinstance(value, str):
        raise BootImageError(f"Некорректное значение kconfig для {key}: {value!r}")
    is_quoted = len(value) >= 2 and value.startswith('"') and value.endswith('"')
    if value not in {"y", "m", "n"} and not is_quoted:
        raise BootImageError(
            f"Некорректное значение kconfig для {key}: {value!r} "
            "(допустимы 'y', 'm', 'n' или строка в двойных кавычках)"
        )


def render_kernel_fragment(*, extra: dict[str, str] | None = None) -> str:
    config: dict[str, str] = dict(REQUIRED_KCONFIG)
    if extra is not None:
        for key, value in extra.items():
            _validate_kconfig_pair(key, value)
            config[key] = value

    lines = [
        f"# AIOS Linux {KERNEL_SERIES} LTS kernel configuration fragment",
    ]
    for key, value in config.items():
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def parse_kconfig_fragment(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        stripped = raw_line.lstrip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            not_set_match = _KCONFIG_NOT_SET_RE.match(stripped)
            if not_set_match:
                result[not_set_match.group(1)] = "n"
            continue
        if "=" not in stripped:
            raise BootImageError(f"Некорректная строка kconfig: {raw_line!r}")
        key, value = stripped.split("=", 1)
        if not _KCONFIG_KEY_RE.match(key):
            raise BootImageError(f"Некорректный ключ kconfig: {key!r}")
        if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        result[key] = value
    return result


def validate_kernel_fragment(text: str) -> list[str]:
    try:
        parsed = parse_kconfig_fragment(text)
    except BootImageError as exc:
        return [str(exc)]

    errors: list[str] = []
    for key, expected in REQUIRED_KCONFIG.items():
        if key not in parsed:
            errors.append(f"Отсутствует обязательная опция {key} (ожидается {expected})")
        elif parsed[key] != expected:
            errors.append(
                f"Опция {key} имеет значение {parsed[key]!r}, ожидается {expected!r}"
            )
    return errors


def render_initramfs_init(
    *,
    engine_cmd: str,
    daemon_cmd: str,
    root_dev: str = "/dev/sda2",
) -> str:
    if not engine_cmd or not engine_cmd.strip():
        raise BootImageError("engine_cmd не может быть пустым")
    if not daemon_cmd or not daemon_cmd.strip():
        raise BootImageError("daemon_cmd не может быть пустым")
    if not root_dev or not root_dev.strip():
        raise BootImageError("root_dev не может быть пустым")

    lines = [
        "#!/bin/sh",
        "set -eu",
        "# AIOS initramfs /init: инференс выполняется в userspace, не в ядре (ring 0).",
        "mkdir -p /proc /sys /dev /mnt/root",
        "mount -t proc proc /proc",
        "mount -t sysfs sysfs /sys",
        "mount -t devtmpfs devtmpfs /dev",
        f"mount -t btrfs -o subvol=@ {root_dev} /mnt/root",
        f"{engine_cmd} &",
        f"exec {daemon_cmd}",
    ]
    return "\n".join(lines) + "\n"


def plan_initramfs(
    *,
    output: str,
    kernel_version: str,
    init_path: str,
    staging_dir: str,
) -> list[list[str]]:
    if not output or not output.strip():
        raise BootImageError("output не может быть пустым")
    if not init_path or not init_path.strip():
        raise BootImageError("init_path не может быть пустым")
    if not staging_dir or not staging_dir.strip():
        raise BootImageError("staging_dir не может быть пустым")
    if not kernel_version or not _KERNEL_VERSION_RE.match(kernel_version):
        raise BootImageError(
            f"Некорректная версия ядра: {kernel_version!r} (ожидается {KERNEL_SERIES} или {KERNEL_SERIES}.x)"
        )

    staged_init = f"{staging_dir.rstrip('/')}/init"
    return [
        ["mkdir", "-p", staging_dir],
        ["cp", init_path, staged_init],
        ["chmod", "0755", staged_init],
        [
            "sh",
            "-c",
            f"cd {staging_dir} && find . -print0 | cpio --null -ov --format=newc | gzip -9 > {output}",
        ],
    ]


def plan_efi_iso(
    *,
    output: str,
    kernel: str,
    initramfs: str,
    work_dir: str,
    label: str = "AIOS",
) -> list[list[str]]:
    for field_name, value in (
        ("output", output),
        ("kernel", kernel),
        ("initramfs", initramfs),
        ("work_dir", work_dir),
        ("label", label),
    ):
        if not value or not value.strip():
            raise BootImageError(f"{field_name} не может быть пустым")

    base = work_dir.rstrip("/")
    return [
        ["mkdir", "-p", f"{base}/EFI/BOOT"],
        ["cp", kernel, f"{base}/EFI/BOOT/BOOTX64.EFI"],
        ["cp", initramfs, f"{base}/initramfs.img"],
        [
            "xorriso",
            "-as",
            "mkisofs",
            "-R",
            "-J",
            "-V",
            label,
            "-o",
            output,
            "-e",
            "EFI/BOOT/BOOTX64.EFI",
            "-no-emul-boot",
            work_dir,
        ],
    ]


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_hyperv_boot_vm(
    *,
    name: str = "aios-boot",
    iso_path: str,
    vm_path: str,
    memory_bytes: int = 4 * 1024 ** 3,
    cpu_count: int = 4,
) -> str:
    if not iso_path or not iso_path.strip():
        raise BootImageError("iso_path не может быть пустым")
    if not vm_path or not vm_path.strip():
        raise BootImageError("vm_path не может быть пустым")
    if not name or not _HYPERV_NAME_RE.match(name):
        raise BootImageError(f"Некорректное имя ВМ: {name!r}")
    if memory_bytes < 1:
        raise BootImageError("memory_bytes должен быть >= 1")
    if cpu_count < 1:
        raise BootImageError("cpu_count должен быть >= 1")

    lines = [
        "#Requires -Version 5.1",
        f"# Создание загрузочной ВМ ИИ-ОС ({name}) в Hyper-V рядом с aios-test.",
        "param(",
        f"    [string]$Name = {_ps_quote(name)},",
        f"    [string]$IsoPath = {_ps_quote(iso_path)},",
        f"    [string]$VmPath = {_ps_quote(vm_path)},",
        f"    [int64]$MemoryBytes = {memory_bytes},",
        f"    [int]$CpuCount = {cpu_count}",
        ")",
        "",
        "New-VM -Name $Name -MemoryStartupBytes $MemoryBytes -Generation 2 -Path $VmPath -NoVHD | Out-Null",
        "Set-VMProcessor -VMName $Name -Count $CpuCount",
        'Set-VMFirmware -VMName $Name -EnableSecureBoot On -SecureBootTemplate "MicrosoftUEFICertificateAuthority"',
        "Add-VMDvdDrive -VMName $Name -Path $IsoPath | Out-Null",
    ]
    return "\n".join(lines) + "\n"

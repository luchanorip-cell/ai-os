"""Чистый планировщик диска GPT/UEFI и подтомов ИИ-ОС, без выполнения команд."""

import re
from pathlib import PurePosixPath

MIB = 1024 ** 2
GIB = 1024 ** 3
ESP_MIB = 512
ROOT_MIN_BYTES = 16 * GIB
RESERVE_BYTES = 8 * GIB
SUBVOLUMES = ["@", "@snapshots", "@models"]
ESP_TYPE = "EF00"
LINUX_TYPE = "8300"

_DEVICE = re.compile(r"/dev/(?:sd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme[0-9]+n[0-9]+|mmcblk[0-9]+)")
_UUID = re.compile(r"[0-9A-Fa-f-]{8,36}")
_INSTALLER_MOUNTS = frozenset({"/run/aios/iso", "/cdrom", "/run/media/installer"})


class DiskError(Exception):
    """Недопустимые параметры диска или раскладки."""


def _int_at_least(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _lsblk_flag(node: dict, key: str) -> bool:
    value = node.get(key, False)
    if type(value) is bool:
        return value
    if (type(value) is int or isinstance(value, str)) and value in (0, 1, "0", "1"):
        return value in (1, "1")
    raise DiskError(f"Некорректный флаг {key} в данных lsblk.")


def _lsblk_size(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        try:
            value = int(value)
        except ValueError:
            raise DiskError("Размер диска в lsblk слишком велик.") from None
    if not _int_at_least(value, 0):
        raise DiskError("Размер диска в lsblk должен быть целым неотрицательным числом байт.")
    return value


def parse_lsblk(data: dict) -> list[dict]:
    """Собрать диски и поднять признаки занятости от всех потомков к диску."""
    if not isinstance(data, dict) or not isinstance(data.get("blockdevices"), list):
        raise DiskError("В данных lsblk нужен список blockdevices.")
    disks = {}

    def visit(node: dict) -> tuple[bool, bool]:
        if not isinstance(node, dict):
            raise DiskError("Узел lsblk должен быть объектом.")
        mountpoints = node.get("mountpoints")
        if mountpoints is None:
            mountpoints = []
        if not isinstance(mountpoints, list) or any(p is not None and not isinstance(p, str) for p in mountpoints):
            raise DiskError("В mountpoints нужен список путей lsblk.")
        mounted = any(mountpoints)
        installer = any(point in _INSTALLER_MOUNTS for point in mountpoints)
        children = node.get("children", [])
        if not isinstance(children, list):
            raise DiskError("В children нужен список дочерних устройств lsblk.")
        for child in children:
            child_mounted, child_installer = visit(child)
            mounted |= child_mounted
            installer |= child_installer

        if node.get("type") == "disk":
            path, name = node.get("path"), node.get("name")
            if not isinstance(path, str) or not path or not isinstance(name, str) or not name:
                raise DiskError("У диска lsblk должны быть путь и имя.")
            model, transport = node.get("model"), node.get("tran")
            if any(value is not None and not isinstance(value, str) for value in (model, transport)):
                raise DiskError("Модель и транспорт диска lsblk должны быть строками.")
            previous = disks.get(path, {})
            disks[path] = dict(
                path=path, name=name, size_bytes=_lsblk_size(node.get("size")),
                model=model or "", transport=transport or "", removable=_lsblk_flag(node, "rm"),
                readonly=_lsblk_flag(node, "ro") or previous.get("readonly", False),
                rotational=_lsblk_flag(node, "rota"), in_use=mounted or previous.get("in_use", False),
                is_installer_media=installer or previous.get("is_installer_media", False),
            )
        return mounted, installer

    for node in data["blockdevices"]:
        visit(node)
    return [disks[path] for path in sorted(disks) if not disks[path]["readonly"]]


def min_disk_bytes(model_bytes: int) -> int:
    if not _int_at_least(model_bytes, 0):
        raise DiskError("Размер модели должен быть целым неотрицательным числом байт.")
    return (ESP_MIB + 2) * MIB + ROOT_MIN_BYTES + model_bytes + RESERVE_BYTES


def plan_layout(disk_bytes: int, *, model_bytes: int) -> dict:
    need = min_disk_bytes(model_bytes)
    if not isinstance(disk_bytes, int) or isinstance(disk_bytes, bool):
        raise DiskError("Размер диска должен быть целым числом байт.")
    if disk_bytes < need:
        raise DiskError(f"Недостаточно места: требуется {need / GIB:.1f} ГиБ, доступно {disk_bytes / GIB:.1f} ГиБ.")
    data_start = 1 + ESP_MIB
    data_size = disk_bytes // MIB - data_start - 1
    data_bytes = data_size * MIB
    return {
        "partitions": [
            dict(number=1, name="ESP", start_mib=1, size_mib=ESP_MIB, fs="vfat", type=ESP_TYPE),
            dict(number=2, name="aios-data", start_mib=data_start, size_mib=data_size, fs="btrfs", type=LINUX_TYPE),
        ],
        "subvolumes": SUBVOLUMES.copy(),
        "data_bytes": data_bytes,
        "free_after_models_bytes": data_bytes - ROOT_MIN_BYTES - model_bytes,
    }


def validate_device(device: str) -> str:
    if not isinstance(device, str) or not _DEVICE.fullmatch(device):
        raise DiskError("Укажите путь к целому диску /dev/sd…, vd…, xvd…, nvme… или mmcblk… (не к разделу).")
    return device


def part_path(device: str, number: int) -> str:
    validate_device(device)
    if not _int_at_least(number, 1) or number > 128:
        raise DiskError("Номер раздела должен быть целым от 1 до 128.")
    separator = "p" if device.startswith(("/dev/nvme", "/dev/mmcblk")) else ""
    return f"{device}{separator}{number}"


def plan_partition_commands(device: str, layout: dict) -> list[list[str]]:
    validate_device(device)
    if not isinstance(layout, dict) or not isinstance(layout.get("partitions"), list) or not layout["partitions"]:
        raise DiskError("В плане разметки нужен список разделов.")
    commands = [["wipefs", "-a", device], ["sgdisk", "--zap-all", device]]
    numbers, ranges = set(), []
    for part in layout["partitions"]:
        if not isinstance(part, dict):
            raise DiskError("Описание раздела должно быть словарём.")
        number, start, size = part.get("number"), part.get("start_mib"), part.get("size_mib")
        name, kind = part.get("name"), part.get("type")
        part_path(device, number)  # Проверяем допустимость номера до построения argv.
        if number in numbers or not _int_at_least(start, 1) or not _int_at_least(size, 1):
            raise DiskError("Нужны уникальные номера, положительные смещения и размеры разделов.")
        if not isinstance(kind, str) or not re.fullmatch(r"[0-9A-Fa-f]{4}", kind):
            raise DiskError("Тип раздела должен быть четырёхзначным шестнадцатеричным кодом.")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", name):
            raise DiskError("Недопустимое имя раздела GPT.")
        numbers.add(number)
        ranges.append((start, start + size))
        commands.append(["sgdisk", "-n", f"{number}:{start}MiB:+{size}MiB", "-t", f"{number}:{kind}",
                         "-c", f"{number}:{name}", device])
    ranges.sort()
    if any(end > next_start for (_, end), (next_start, _) in zip(ranges, ranges[1:])):
        raise DiskError("Разделы в плане пересекаются.")
    commands.extend([["partprobe", device], ["udevadm", "settle"]])
    return commands


def btrfs_mount_opts(rotational: bool) -> str:
    if not isinstance(rotational, bool):
        raise DiskError("Признак вращающегося диска должен быть логическим.")
    common = "noatime,compress=zstd:1,space_cache=v2"
    return common + (",autodefrag" if rotational else ",ssd,discard=async")


def _target_path(target: str) -> str:
    if not isinstance(target, str) or not target or any(c in target for c in "\x00\r\n"):
        raise DiskError("Недопустимый путь монтирования целевой системы.")
    path = PurePosixPath(target)
    if not path.is_absolute() or len(path.parts) < 2 or ".." in path.parts:
        raise DiskError("Точка монтирования цели должна быть абсолютным путём, не / и без ..")
    return str(path)


def plan_format_and_mount(device: str, *, target: str = "/mnt/target", rotational: bool = False) -> list[list[str]]:
    target = _target_path(target)
    esp, data = part_path(device, 1), part_path(device, 2)
    opts = btrfs_mount_opts(rotational)
    snapshots, models, efi = (f"{target}/{path}" for path in (".snapshots", "models", "boot/efi"))
    return [
        ["mkfs.vfat", "-F", "32", "-n", "AIOS-ESP", esp],
        ["mkfs.btrfs", "-f", "-L", "aios-data", data],
        ["mkdir", "-p", "/aios-top"],
        ["mount", data, "/aios-top"],
        *[["btrfs", "subvolume", "create", f"/aios-top/{name}"] for name in SUBVOLUMES],
        ["umount", "/aios-top"],
        ["mount", "-o", f"subvol=@,{opts}", data, target],
        ["mkdir", "-p", snapshots, models, efi],
        ["mount", "-o", f"subvol=@snapshots,{opts}", data, snapshots],
        ["mount", "-o", f"subvol=@models,{opts}", data, models],
        ["btrfs", "property", "set", models, "compression", "none"],
        ["mount", esp, efi],
    ]


def render_fstab(*, esp_uuid: str, data_uuid: str, rotational: bool = False) -> str:
    if any(not isinstance(value, str) or not _UUID.fullmatch(value) for value in (esp_uuid, data_uuid)):
        raise DiskError("Некорректный UUID раздела.")
    opts = btrfs_mount_opts(rotational)
    return (
        f"UUID={data_uuid} / btrfs subvol=@,{opts} 0 0\n"
        f"UUID={data_uuid} /.snapshots btrfs subvol=@snapshots,{opts} 0 0\n"
        f"UUID={data_uuid} /models btrfs subvol=@models,{opts} 0 0\n"
        f"UUID={esp_uuid} /boot/efi vfat umask=0077,shortname=winnt 0 2\n"
    )


def plan_bootloader(*, device: str, target: str = "/mnt/target") -> list[list[str]]:
    validate_device(device)
    target = _target_path(target)
    esp = f"{target}/boot/efi/EFI"
    payload = f"{target}/aios/payload/BOOTX64.EFI"
    return [
        ["mkdir", "-p", f"{esp}/BOOT", f"{esp}/aios"],
        ["cp", payload, f"{esp}/BOOT/BOOTX64.EFI"],
        ["cp", payload, f"{esp}/aios/aios.efi"],
        ["efibootmgr", "--create", "--disk", device, "--part", "1", "--label", "AI-OS",
         "--loader", r"\EFI\aios\aios.efi"],
        ["sync"],
    ]


def erase_phrase(device: str) -> str:
    return f"СТЕРЕТЬ {validate_device(device)}"


def check_erase_confirmation(device: str, typed: str) -> bool:
    phrase = erase_phrase(device)
    return isinstance(typed, str) and typed.strip() == phrase

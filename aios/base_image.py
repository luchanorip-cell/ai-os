"""Детерминированный план базового образа без выполнения команд."""

import re

ROOT_SUBVOL = "@"
SNAPSHOTS_SUBVOL = "@snapshots"

_PACKAGE_NAME = re.compile(r"[a-z0-9.+-]+")


class ImageError(Exception):
    """Некорректный параметр плана образа."""


def _require_nonempty(**values: str) -> None:
    for name, value in values.items():
        if not isinstance(value, str) or not value:
            raise ImageError(f"{name}: ожидается непустая строка")


def subvol_mounts(btrfs_root: str) -> dict[str, str]:
    """Вернуть точки монтирования корня и снимков на томе."""
    _require_nonempty(btrfs_root=btrfs_root)
    if not btrfs_root.startswith("/"):
        raise ImageError("btrfs_root: ожидается абсолютный путь")
    root = btrfs_root if btrfs_root == "/" else btrfs_root.removesuffix("/")
    prefix = "" if root == "/" else root
    return {ROOT_SUBVOL: root, SNAPSHOTS_SUBVOL: f"{prefix}/{SNAPSHOTS_SUBVOL}"}


def plan_btrfs_setup(device: str, mnt: str) -> list[list[str]]:
    """Вернуть argv для форматирования раздела и монтирования подтомов."""
    _require_nonempty(device=device, mnt=mnt)
    prefix = mnt.rstrip("/")
    snapshots_mount = f"{prefix}/.snapshots"
    return [
        ["mkfs.btrfs", "-f", "-L", "aios", device],
        ["mkdir", "-p", mnt],
        ["mount", device, mnt],
        ["btrfs", "subvolume", "create", f"{prefix}/{ROOT_SUBVOL}"],
        ["btrfs", "subvolume", "create", f"{prefix}/{SNAPSHOTS_SUBVOL}"],
        ["umount", mnt],
        ["mount", "-o", f"subvol={ROOT_SUBVOL}", device, mnt],
        ["mkdir", "-p", snapshots_mount],
        ["mount", "-o", f"subvol={SNAPSHOTS_SUBVOL}", device, snapshots_mount],
    ]


def plan_debootstrap(
    *, target: str, distro: str, mirror: str, include: list[str] | None = None
) -> list[str]:
    """Вернуть argv для debootstrap с вариантом minbase."""
    _require_nonempty(target=target, distro=distro, mirror=mirror)
    argv = ["debootstrap", "--variant=minbase"]
    if include:
        for package in include:
            if not isinstance(package, str) or not _PACKAGE_NAME.fullmatch(package):
                raise ImageError(f"Недопустимое имя пакета: {package!r}")
        argv.append("--include=" + ",".join(include))
    return argv + [distro, target, mirror]


def render_fstab(*, uuid: str) -> str:
    """Сформировать две записи fstab для одного тома btrfs."""
    _require_nonempty(uuid=uuid)
    options = "defaults,compress=zstd:1,noatime"
    return (
        f"UUID={uuid} / btrfs subvol={ROOT_SUBVOL},{options} 0 0\n"
        f"UUID={uuid} /.snapshots btrfs subvol={SNAPSHOTS_SUBVOL},{options} 0 0\n"
    )


def render_mkosi_conf(*, distro: str, release: str, packages: list[str]) -> str:
    """Сформировать конфигурацию mkosi с заданным порядком пакетов."""
    _require_nonempty(distro=distro, release=release)
    return (
        f"[Distribution]\nDistribution={distro}\nRelease={release}\n\n"
        f"[Content]\nPackages={' '.join(packages)}\n"
    )

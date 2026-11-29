import pytest

from aios.base_image import (
    ROOT_SUBVOL,
    SNAPSHOTS_SUBVOL,
    ImageError,
    plan_btrfs_setup,
    plan_debootstrap,
    render_fstab,
    render_mkosi_conf,
    subvol_mounts,
)


def test_constants() -> None:
    assert ROOT_SUBVOL == "@"
    assert SNAPSHOTS_SUBVOL == "@snapshots"


def test_subvol_mounts() -> None:
    assert subvol_mounts("/mnt") == {"@": "/mnt", "@snapshots": "/mnt/@snapshots"}
    assert subvol_mounts("/mnt/") == {"@": "/mnt", "@snapshots": "/mnt/@snapshots"}
    assert subvol_mounts("/") == {"@": "/", "@snapshots": "/@snapshots"}
    with pytest.raises(ImageError):
        subvol_mounts("")


def test_plan_btrfs_setup() -> None:
    cmds = plan_btrfs_setup("/dev/sdb1", "/mnt")
    assert cmds[0] == ["mkfs.btrfs", "-f", "-L", "aios", "/dev/sdb1"]
    assert cmds[3] == ["btrfs", "subvolume", "create", "/mnt/@"]
    assert cmds[4] == ["btrfs", "subvolume", "create", "/mnt/@snapshots"]
    assert cmds[6] == ["mount", "-o", "subvol=@", "/dev/sdb1", "/mnt"]
    assert cmds[8] == ["mount", "-o", "subvol=@snapshots", "/dev/sdb1", "/mnt/.snapshots"]
    assert len(cmds) == 9
    with pytest.raises(ImageError):
        plan_btrfs_setup("", "/mnt")


def test_debootstrap() -> None:
    cmd = plan_debootstrap(
        target="/mnt",
        distro="bookworm",
        mirror="https://deb.debian.org/debian",
        include=["openssh-server", "btrfs-progs"],
    )
    assert cmd[:2] == ["debootstrap", "--variant=minbase"]
    assert cmd[2] == "--include=openssh-server,btrfs-progs"
    assert cmd[3:] == ["bookworm", "/mnt", "https://deb.debian.org/debian"]
    cmd2 = plan_debootstrap(target="/mnt", distro="bookworm", mirror="http://example")
    assert all(not a.startswith("--include=") for a in cmd2)
    with pytest.raises(ImageError):
        plan_debootstrap(target="/mnt", distro="bookworm", mirror="http://x", include=["Foo"])
    with pytest.raises(ImageError):
        plan_debootstrap(target="", distro="bookworm", mirror="http://x")


def test_fstab() -> None:
    text = render_fstab(uuid="1234-ABCD")
    assert "UUID=1234-ABCD" in text
    assert "subvol=@" in text
    assert "subvol=@snapshots" in text
    assert "/.snapshots" in text
    assert "btrfs" in text
    assert "compress=zstd:1" in text
    with pytest.raises(ImageError):
        render_fstab(uuid="")


def test_mkosi() -> None:
    conf = render_mkosi_conf(distro="debian", release="bookworm", packages=["systemd", "btrfs-progs"])
    assert "[Distribution]" in conf
    assert "Distribution=debian" in conf
    assert "Release=bookworm" in conf
    assert "[Content]" in conf
    assert "Packages=systemd btrfs-progs" in conf
    with pytest.raises(ImageError):
        render_mkosi_conf(distro="", release="bookworm", packages=[])

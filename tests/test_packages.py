import pytest

from aios.packages import (
    SYSROOT,
    SYSROOT_SUBVOL,
    PackageError,
    plan_apk_install,
    plan_sysroot_setup,
    render_apk_repositories,
    validate_packages,
)


def test_validate_and_repos() -> None:
    assert SYSROOT == "/aios/sysroot" and SYSROOT_SUBVOL == "@sysroot"
    assert validate_packages(["bash", "btrfs-progs"]) == ["bash", "btrfs-progs"]
    with pytest.raises(PackageError):
        validate_packages(["Foo"])
    with pytest.raises(PackageError):
        validate_packages([])
    text = render_apk_repositories(mirror="https://dl-cdn.alpinelinux.org/alpine")
    assert "https://dl-cdn.alpinelinux.org/alpine" in text
    assert "v3.21" in text
    with pytest.raises(PackageError):
        render_apk_repositories(mirror="")


def test_sysroot_setup() -> None:
    cmds = plan_sysroot_setup(top="/aios-top")
    flat = " ".join(" ".join(c) for c in cmds)
    assert "/aios-top/@sysroot" in flat
    assert any(c[:4] == ["btrfs", "subvolume", "create", "/aios-top/@sysroot"] for c in cmds)
    assert any(c[0] == "mkdir" and SYSROOT in c for c in cmds)
    assert "subvol=@sysroot" in flat and SYSROOT in flat
    with pytest.raises(PackageError):
        plan_sysroot_setup(top="")


def test_install_with_snapshots() -> None:
    plan = plan_apk_install(
        packages=["htop"],
        snapshot_dir="/aios-top/@snapshots",
        prefix="aios",
        before_name="pre-pkg",
        after_name="post-pkg",
        snapshot_enabled=True,
        require_success=True,
        snapshot_ok=True,
    )
    assert plan["execute"] is True
    kinds = [s["kind"] for s in plan["steps"]]
    assert kinds == ["snapshot_before", "apk_update", "apk_install", "snapshot_after"]
    assert plan["steps"][0]["argv"] == [
        "btrfs",
        "subvolume",
        "snapshot",
        "-r",
        "/aios",
        "/aios-top/@snapshots/aios-pre-pkg",
    ]
    upd = plan["steps"][1]["argv"]
    assert upd[0] == "apk" and "--root" in upd and SYSROOT in upd and "update" in upd
    inst = plan["steps"][2]["argv"]
    assert inst[0] == "apk" and "add" in inst and inst[-1] == "htop" and SYSROOT in inst
    assert plan["steps"][3]["argv"][-1] == "/aios-top/@snapshots/aios-post-pkg"


def test_blocked_and_no_snapshot() -> None:
    blocked = plan_apk_install(
        packages=["htop"],
        snapshot_dir="/aios-top/@snapshots",
        prefix="aios",
        before_name="pre",
        after_name="post",
        snapshot_enabled=True,
        require_success=True,
        snapshot_ok=False,
    )
    assert blocked["execute"] is False and blocked["steps"] == [] and blocked["reason"].strip()
    nosnap = plan_apk_install(
        packages=["htop"],
        snapshot_dir="/x",
        prefix="p",
        before_name="a",
        after_name="b",
        snapshot_enabled=False,
        require_success=True,
        snapshot_ok=False,
    )
    assert nosnap["execute"] is True
    assert [s["kind"] for s in nosnap["steps"]] == ["apk_update", "apk_install"]
    with pytest.raises(PackageError):
        plan_apk_install(
            packages=["HTOP"],
            snapshot_dir="/s",
            prefix="p",
            before_name="a",
            after_name="b",
            snapshot_enabled=True,
            require_success=True,
            snapshot_ok=True,
        )

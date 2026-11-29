import pytest

from aios.apt_snapshots import AptError, plan_apt_install, validate_packages


def test_validate() -> None:
    assert validate_packages(["htop", "btrfs-progs"]) == ["htop", "btrfs-progs"]
    with pytest.raises(AptError):
        validate_packages([])
    with pytest.raises(AptError):
        validate_packages(["Htop"])
    with pytest.raises(AptError):
        validate_packages(["htop", "htop"])
    with pytest.raises(AptError):
        validate_packages(["foo;rm"])


def test_blocked_without_snapshot() -> None:
    plan = plan_apt_install(
        ["htop"],
        snapshot_enabled=True,
        require_success=True,
        snapshot_ok=False,
    )
    assert plan["execute"] is False
    assert plan["steps"] == []
    assert plan["reason"]


def test_full_plan() -> None:
    plan = plan_apt_install(
        ["openssh-server", "htop"],
        snapshot_enabled=True,
        require_success=True,
        snapshot_ok=True,
        snapshot_dir="/.snapshots/",
        prefix="aios",
        before_name="pre-apt",
        after_name="post-apt",
    )
    assert plan["execute"] is True
    kinds = [s["kind"] for s in plan["steps"]]
    assert kinds == ["snapshot_before", "apt_update", "apt_install", "snapshot_after"]
    assert plan["steps"][0]["argv"] == [
        "btrfs", "subvolume", "snapshot", "-r", "/", "/.snapshots/aios-pre-apt",
    ]
    assert plan["steps"][1]["argv"] == ["apt-get", "update"]
    assert plan["steps"][2]["argv"] == [
        "apt-get", "-y", "--no-install-recommends", "install", "openssh-server", "htop",
    ]
    assert plan["steps"][3]["argv"][-1] == "/.snapshots/aios-post-apt"


def test_no_snapshots() -> None:
    plan = plan_apt_install(
        ["htop"],
        snapshot_enabled=False,
        require_success=True,
        snapshot_ok=False,
    )
    assert plan["execute"] is True
    assert [s["kind"] for s in plan["steps"]] == ["apt_update", "apt_install"]


def test_empty_names_when_snapshots_on() -> None:
    with pytest.raises(AptError):
        plan_apt_install(
            ["htop"],
            snapshot_enabled=True,
            require_success=False,
            snapshot_ok=True,
            prefix="",
        )

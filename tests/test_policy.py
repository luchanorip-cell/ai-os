import pytest

from aios.daemon.policy import LAB_ONLY_TOOLS, SAFE_TOOLS, classify_tool, plan_action


def test_sets() -> None:
    assert SAFE_TOOLS == frozenset({"shell", "packages", "files"})
    assert LAB_ONLY_TOOLS == frozenset({"kmod", "ebpf", "kbuild"})
    assert not (SAFE_TOOLS & LAB_ONLY_TOOLS)


def test_classify() -> None:
    assert classify_tool("shell") == "safe"
    assert classify_tool("kbuild") == "lab_only"
    assert classify_tool("Shell") == "unknown"
    assert classify_tool("reboot") == "unknown"


def test_safe_blocked_without_snapshot() -> None:
    p = plan_action(
        "packages",
        lab_available=False,
        snapshots_enabled=True,
        require_success=True,
        last_snapshot_ok=False,
    )
    assert p["allowed"] is False
    assert p["run_in"] == "host"
    assert p["need_snapshot"] is True
    assert len(p["reason"]) > 0


def test_safe_allowed_when_snapshot_ok() -> None:
    p = plan_action(
        "files",
        lab_available=False,
        snapshots_enabled=True,
        require_success=True,
        last_snapshot_ok=True,
    )
    assert p["allowed"] is True
    assert p["run_in"] == "host"


def test_lab_only_refuses_host() -> None:
    p = plan_action(
        "ebpf",
        lab_available=False,
        snapshots_enabled=True,
        require_success=True,
        last_snapshot_ok=True,
    )
    assert p["allowed"] is False
    assert p["run_in"] is None
    assert p["need_snapshot"] is True


def test_lab_only_allowed_in_lab() -> None:
    p = plan_action(
        "kmod",
        lab_available=True,
        snapshots_enabled=True,
        require_success=True,
        last_snapshot_ok=True,
    )
    assert p == p | {"allowed": True, "run_in": "lab", "need_snapshot": True}
    assert p["reason"]


def test_lab_only_blocked_by_snapshot_keeps_target() -> None:
    p = plan_action(
        "kbuild",
        lab_available=True,
        snapshots_enabled=True,
        require_success=True,
        last_snapshot_ok=False,
    )
    assert p["allowed"] is False
    assert p["run_in"] == "lab"


def test_unknown() -> None:
    p = plan_action(
        "format-disk",
        lab_available=True,
        snapshots_enabled=False,
        require_success=False,
        last_snapshot_ok=False,
    )
    assert p["allowed"] is False
    assert p["run_in"] is None
    assert p["need_snapshot"] is False

from datetime import datetime

import pytest

from aios.snapshots import (
    build_snapshot_commands,
    grub_rootflags,
    parse_subvolume_list,
    should_block_mutation,
    snapshot_name,
)


def test_snapshot_name_basic() -> None:
    when = datetime(2026, 11, 28, 16, 30, 5)
    assert snapshot_name("aios", when, "apt install") == "aios-20261128-163005-apt-install"


def test_snapshot_name_sanitize_and_trim() -> None:
    when = datetime(2026, 1, 2, 3, 4, 5)
    name = snapshot_name("aios", when, "!!!")
    assert name == "aios-20260102-030405-change"
    long = "A" * 40 + " " + "B" * 10
    name = snapshot_name("p", when, long)
    slug = name.split("-", 3)[-1] if False else name[len("p-20260102-030405-"):]
    assert len(slug) <= 32
    assert not slug.endswith("-")
    assert " " not in name


def test_build_commands() -> None:
    cmds = build_snapshot_commands(subvolume="/", snapshot_dir="/.snapshots/", name="aios-1")
    assert cmds == [
        ["mkdir", "-p", "/.snapshots/"],
        ["btrfs", "subvolume", "snapshot", "-r", "/", "/.snapshots/aios-1"],
    ]


def test_build_commands_empty() -> None:
    with pytest.raises(ValueError):
        build_snapshot_commands(subvolume="/", snapshot_dir="/.snapshots", name="")


def test_parse_list() -> None:
    text = (
        "ID 256 gen 10 top level 5 path @\n"
        "\n"
        "ID 312 gen 88 top level 5 path @snapshots/aios-20261128-163000-apt\n"
    )
    rows = parse_subvolume_list(text)
    assert rows[0] == {"id": 256, "gen": 10, "top_level": 5, "path": "@"}
    assert rows[1]["path"] == "@snapshots/aios-20261128-163000-apt"
    assert rows[1]["id"] == 312


def test_parse_bad_line() -> None:
    with pytest.raises(ValueError):
        parse_subvolume_list("ID not-a-number gen 1 top level 1 path x\n")


def test_grub_rootflags() -> None:
    assert grub_rootflags("@snapshots/aios-1") == "rootflags=subvol=@snapshots/aios-1"
    with pytest.raises(ValueError):
        grub_rootflags("")


def test_block_policy() -> None:
    assert should_block_mutation(enabled=True, require_success=True, last_snapshot_ok=False) is True
    assert should_block_mutation(enabled=True, require_success=True, last_snapshot_ok=True) is False
    assert should_block_mutation(enabled=True, require_success=False, last_snapshot_ok=False) is False
    assert should_block_mutation(enabled=False, require_success=True, last_snapshot_ok=False) is False

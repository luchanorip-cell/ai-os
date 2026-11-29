import json
from pathlib import Path

import pytest

from aios.journal import (
    JournalError,
    SECRET_KEYS,
    append_jsonl,
    apply_confirmation,
    format_jsonl,
    make_entry,
    needs_confirmation,
    redact,
)


def test_redact_does_not_mutate() -> None:
    src = {"api_key": "sk-live", "nested": [{"Password": "x"}], "ok": 1}
    out = redact(src)
    assert out["api_key"] == "***"
    assert out["nested"][0]["Password"] == "***"
    assert out["ok"] == 1
    assert src["api_key"] == "sk-live"
    assert "api_key" in SECRET_KEYS


def test_make_and_format(tmp_path: Path) -> None:
    entry = make_entry(
        ts="2026-11-28T17:00:00+03:00",
        session="s1",
        tool="packages",
        args={"pkgs": ["htop"], "token": "abc"},
        snapshot_id="aios-1",
        exit_code=0,
        result="ok",
    )
    assert entry["args"]["token"] == "***"
    line = format_jsonl(entry)
    assert "\n" not in line
    parsed = json.loads(line)
    assert parsed["tool"] == "packages"
    path = tmp_path / "log" / "actions.jsonl"
    append_jsonl(path, entry)
    append_jsonl(path, entry)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    with pytest.raises(JournalError):
        make_entry(ts="", session="s", tool="shell", args={}, snapshot_id=None, exit_code=None, result="")


def test_confirmation_policy() -> None:
    assert needs_confirmation("packages") is True
    assert needs_confirmation("kmod") is True
    assert needs_confirmation("shell") is False
    assert needs_confirmation("files", {"op": "read"}) is False
    assert needs_confirmation("files", {"op": "write"}) is True
    with pytest.raises(JournalError):
        needs_confirmation("reboot")

    blocked = apply_confirmation(tool="packages", allowed_by_policy=False, confirmed=True)
    assert blocked["execute"] is False
    need = apply_confirmation(tool="packages", allowed_by_policy=True, confirmed=False)
    assert need["execute"] is False
    ok = apply_confirmation(tool="packages", allowed_by_policy=True, confirmed=True)
    assert ok["execute"] is True
    shell = apply_confirmation(tool="shell", allowed_by_policy=True, confirmed=False)
    assert shell["execute"] is True
    assert all(isinstance(x["reason"], str) and x["reason"] for x in (blocked, need, ok, shell))

import pytest

from aios.autoupdate import (
    ALLOWED_MODES,
    DEFAULT_BRANCH,
    DEFAULT_REMOTE,
    UpdateError,
    decide,
    format_journal_entry,
    is_trusted_source,
    normalize_remote,
    parse_update_config,
    plan_apply_commands,
    plan_rollback,
    plan_snapshot,
    render_update_service,
    render_update_timer,
    run_update,
)


def test_constants_and_normalize() -> None:
    assert ALLOWED_MODES == frozenset({"auto", "notify", "off"})
    assert DEFAULT_REMOTE == "https://github.com/luchanorip-cell/ai-os.git"
    assert DEFAULT_BRANCH == "main"
    assert normalize_remote("https://github.com/luchanorip-cell/ai-os.git") == normalize_remote(
        "https://github.com/luchanorip-cell/ai-os/"
    )
    assert normalize_remote("https://example.com/repo.GIT") == normalize_remote("https://example.com/repo")
    assert normalize_remote("  https://example.com/repo.GIT  ") == normalize_remote("https://example.com/repo")
    with pytest.raises(UpdateError):
        normalize_remote("   ")


def test_parse_update_config() -> None:
    cfg = parse_update_config({"update": {}})
    assert cfg["mode"] == "off"
    assert cfg["remote_url"] == DEFAULT_REMOTE
    assert cfg["branch"] == DEFAULT_BRANCH
    assert cfg["pinned_remote"] == cfg["remote_url"]
    assert cfg["require_signature"] is False
    custom = parse_update_config(
        {
            "update": {
                "mode": "auto",
                "remote_url": "https://git.example/ai-os.git",
                "branch": "main",
                "pinned_remote": "https://git.example/ai-os.git",
                "require_signature": True,
            }
        }
    )
    assert custom["mode"] == "auto" and custom["require_signature"] is True
    with pytest.raises(UpdateError):
        parse_update_config({"update": {"mode": "maybe"}})
    with pytest.raises(UpdateError):
        parse_update_config({})
    with pytest.raises(UpdateError):
        parse_update_config({"update": {"mode": "auto", "remote_url": "  "}})


def test_trusted_and_decide() -> None:
    url = "https://github.com/luchanorip-cell/ai-os.git"
    pinned = "https://github.com/luchanorip-cell/ai-os"
    assert is_trusted_source(remote_url=url, pinned_remote=pinned, signature_ok=None) is True
    assert is_trusted_source(remote_url=url, pinned_remote=pinned, signature_ok=True) is True
    assert is_trusted_source(remote_url=url, pinned_remote=pinned, signature_ok=False) is False
    assert is_trusted_source(remote_url=url, pinned_remote="https://evil.example/ai-os.git", signature_ok=True) is False
    assert decide(mode="off", current_sha="aaa", fetched_sha="bbb", trusted=True)["action"] == "noop"
    assert decide(mode="auto", current_sha="aaa", fetched_sha="aaa", trusted=False)["action"] == "noop"
    rejected = decide(mode="auto", current_sha="aaa", fetched_sha="bbb", trusted=False)
    assert rejected["action"] == "reject" and rejected["reason"].strip()
    assert decide(mode="notify", current_sha="aaa", fetched_sha="bbb", trusted=True)["action"] == "notify"
    assert decide(mode="auto", current_sha="aaa", fetched_sha="bbb", trusted=True)["action"] == "apply"
    with pytest.raises(UpdateError):
        decide(mode="auto", current_sha="", fetched_sha="bbb", trusted=True)


def test_plans() -> None:
    cmds = plan_snapshot(subvolume="/", snapshot_dir="/.snapshots", name="aios-pre-update")
    assert cmds == [
        ["mkdir", "-p", "/.snapshots"],
        ["btrfs", "subvolume", "snapshot", "-r", "/", "/.snapshots/aios-pre-update"],
    ]
    apply = plan_apply_commands(
        work_tree="/opt/ai-os",
        remote_url=DEFAULT_REMOTE,
        branch="main",
        sha="abc1234",
    )
    flat = " ".join(" ".join(c) for c in apply)
    assert any(c[0] == "git" or "git" in c for c in apply)
    assert "/opt/ai-os" in flat and DEFAULT_REMOTE in flat and "abc1234" in flat
    assert "fetch" in flat and "main" in flat
    assert "reset" in flat or "checkout" in flat
    rb = plan_rollback(snapshot_path="/.snapshots/aios-pre-update", subvolume="/")
    rflat = " ".join(" ".join(c) for c in rb)
    assert "btrfs" in rflat and "snapshot" in rflat
    assert "/.snapshots/aios-pre-update" in rflat and "/" in rflat
    with pytest.raises(UpdateError):
        plan_snapshot(subvolume="/", snapshot_dir="", name="x")


def test_journal_and_units() -> None:
    entry = format_journal_entry(event="applied", sha="abc", reason="обновление применено")
    assert entry == {"event": "applied", "sha": "abc", "reason": "обновление применено"}
    with pytest.raises(UpdateError):
        format_journal_entry(event="applied", sha="abc", reason="  ")
    unit = render_update_service(config_path="/etc/aios.yaml")
    assert "[Unit]" in unit and "[Service]" in unit and "[Install]" in unit
    assert "Type=oneshot" in unit
    assert "aios-update" in unit and "/etc/aios.yaml" in unit
    assert "WantedBy=multi-user.target" in unit
    timer = render_update_timer(on_calendar="hourly")
    assert "[Timer]" in timer
    assert "OnCalendar=hourly" in timer
    assert "Persistent=true" in timer or "Persistent=True" in timer
    assert "WantedBy=timers.target" in timer
    with pytest.raises(UpdateError):
        render_update_timer(on_calendar="")


def test_run_update_paths() -> None:
    calls = {"n": 0}

    def ok() -> dict:
        calls["n"] += 1
        return {"ok": True, "status": "ok"}

    def bad() -> dict:
        calls["n"] += 1
        return {"ok": False, "status": "unhealthy"}

    def boom() -> dict:
        calls["n"] += 1
        raise OSError("down")

    applied = run_update(
        mode="auto",
        current_sha="aaa",
        fetched_sha="bbb",
        trusted=True,
        snapshot_ok=True,
        healthcheck=ok,
    )
    assert applied["action"] == "apply"
    assert applied["status"] == "applied"
    assert applied["rolled_back"] is False
    assert applied["journal"][0]["event"] == "applied"
    assert applied["journal"][0]["sha"] == "bbb"
    assert calls["n"] == 1

    rolled = run_update(
        mode="auto",
        current_sha="aaa",
        fetched_sha="bbb",
        trusted=True,
        snapshot_ok=True,
        healthcheck=bad,
    )
    assert rolled["status"] == "rolled_back" and rolled["rolled_back"] is True
    assert any(e["event"] == "rolled_back" for e in rolled["journal"])
    assert rolled["reason"].strip()

    calls["n"] = 0
    blocked = run_update(
        mode="auto",
        current_sha="aaa",
        fetched_sha="bbb",
        trusted=True,
        snapshot_ok=False,
        healthcheck=ok,
    )
    assert blocked["action"] == "blocked" and blocked["status"] == "blocked"
    assert blocked["rolled_back"] is False
    assert calls["n"] == 0
    assert "сним" in blocked["reason"].lower() or "снапш" in blocked["reason"].lower()

    calls["n"] = 0
    notified = run_update(
        mode="notify",
        current_sha="aaa",
        fetched_sha="bbb",
        trusted=True,
        snapshot_ok=True,
        healthcheck=ok,
    )
    assert notified["action"] == "notify" and notified["rolled_back"] is False
    assert calls["n"] == 0
    assert notified["journal"][0]["event"] == "notify"

    rejected = run_update(
        mode="auto",
        current_sha="aaa",
        fetched_sha="bbb",
        trusted=False,
        snapshot_ok=True,
        healthcheck=ok,
    )
    assert rejected["action"] == "reject"

    calls["n"] = 0
    crashed = run_update(
        mode="auto",
        current_sha="aaa",
        fetched_sha="ccc",
        trusted=True,
        snapshot_ok=True,
        healthcheck=boom,
    )
    assert crashed["status"] == "rolled_back" and crashed["rolled_back"] is True
    assert calls["n"] == 1

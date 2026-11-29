import json

import pytest

from aios.tools import (
    LAB_ONLY_TOOLS,
    SAFE_TOOLS,
    ToolsError,
    format_tool_result,
    needs_confirmation,
    parse_tool_calls,
    plan_tool,
    run_tool_loop,
)


def _payload(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message}]}


def test_constants_and_confirmation() -> None:
    assert SAFE_TOOLS == frozenset({"shell", "files", "sysctl", "service", "packages"})
    assert LAB_ONLY_TOOLS == frozenset({"kmod", "ebpf", "kbuild"})
    assert needs_confirmation("packages") is True
    assert needs_confirmation("kmod") is True
    assert needs_confirmation("files", {"op": "write"}) is True
    assert needs_confirmation("files", {"op": "read"}) is False
    assert needs_confirmation("sysctl", {"op": "set"}) is True
    assert needs_confirmation("sysctl", {"op": "read"}) is False
    assert needs_confirmation("service", {"op": "restart"}) is True
    assert needs_confirmation("service", {"op": "status"}) is False
    assert needs_confirmation("shell") is False
    with pytest.raises(ToolsError):
        needs_confirmation("drop-db")


def test_parse_and_plan() -> None:
    raw = _payload(
        tool_calls=[
            {
                "id": "c1",
                "function": {"name": "shell", "arguments": json.dumps({"cmd": "uname -r"})},
            }
        ]
    )
    calls = parse_tool_calls(raw)
    assert calls == [{"id": "c1", "name": "shell", "args": {"cmd": "uname -r"}}]
    assert parse_tool_calls(_payload(content="привет")) == []
    with pytest.raises(ToolsError):
        parse_tool_calls({"choices": []})
    host = plan_tool(
        "shell",
        {"cmd": "uname"},
        allowed_by_policy=True,
        confirmed=True,
        snapshot_ok=True,
        lab_available=False,
    )
    assert host["execute"] is True and host["run_in"] == "host" and host["need_snapshot"] is True
    denied = plan_tool(
        "packages",
        {"name": "htop"},
        allowed_by_policy=True,
        confirmed=False,
        snapshot_ok=True,
        lab_available=False,
    )
    assert denied["execute"] is False and denied["reason"].strip()
    nosnap = plan_tool(
        "shell",
        {},
        allowed_by_policy=True,
        confirmed=True,
        snapshot_ok=False,
        lab_available=False,
    )
    assert nosnap["execute"] is False and nosnap["need_snapshot"] is True
    lab = plan_tool(
        "kmod",
        {"name": "foo"},
        allowed_by_policy=True,
        confirmed=True,
        snapshot_ok=True,
        lab_available=True,
    )
    assert lab["execute"] is True and lab["run_in"] == "lab"
    no_lab = plan_tool(
        "kmod",
        {"name": "foo"},
        allowed_by_policy=True,
        confirmed=True,
        snapshot_ok=True,
        lab_available=False,
    )
    assert no_lab["execute"] is False
    read = plan_tool(
        "files",
        {"op": "read", "path": "/etc/aios/aios.yaml"},
        allowed_by_policy=True,
        confirmed=True,
        snapshot_ok=True,
        lab_available=False,
    )
    assert read["execute"] is True and read["need_snapshot"] is False
    blocked_policy = plan_tool(
        "shell",
        {},
        allowed_by_policy=False,
        confirmed=True,
        snapshot_ok=True,
        lab_available=False,
    )
    assert blocked_policy["execute"] is False


def test_format_and_loop() -> None:
    msg = format_tool_result(call_id="c1", name="shell", content="6.18.65-aios")
    assert msg["role"] == "tool" and msg["tool_call_id"] == "c1" and msg["content"] == "6.18.65-aios"
    calls = {"n": 0}

    def fake_model(messages):
        calls["n"] += 1
        if calls["n"] == 1:
            return _payload(
                tool_calls=[
                    {
                        "id": "c1",
                        "function": {"name": "shell", "arguments": json.dumps({"cmd": "uname -r"})},
                    }
                ]
            )
        return _payload(content="ядро 6.18")

    def executor(name, args):
        assert name == "shell"
        return "6.18.65-aios"

    result = run_tool_loop(
        messages=[{"role": "user", "content": "какое ядро?"}],
        fake_model=fake_model,
        executor=executor,
        confirm=lambda n, a: True,
        snapshot_ok=True,
        lab_available=False,
    )
    assert result["ok"] is True
    assert result["text"] == "ядро 6.18"
    assert result["steps"] == 2
    assert result["blocked"] == []
    assert calls["n"] == 2

    def refuse(n, a):
        return False

    calls["n"] = 0

    def fake_pkg(messages):
        calls["n"] += 1
        if calls["n"] == 1:
            return _payload(
                tool_calls=[
                    {
                        "id": "c2",
                        "function": {"name": "packages", "arguments": json.dumps({"name": "htop"})},
                    }
                ]
            )
        return _payload(content="нужно подтверждение")

    blocked = run_tool_loop(
        messages=[{"role": "user", "content": "поставь htop"}],
        fake_model=fake_pkg,
        executor=lambda n, a: "should-not-run",
        confirm=refuse,
        snapshot_ok=True,
        lab_available=False,
    )
    assert "packages" in blocked["blocked"]
    assert blocked["text"] == "нужно подтверждение"
    with pytest.raises(ToolsError):
        run_tool_loop(
            messages=[],
            fake_model=fake_model,
            executor=executor,
            confirm=lambda n, a: True,
            snapshot_ok=True,
            lab_available=False,
            max_steps=0,
        )

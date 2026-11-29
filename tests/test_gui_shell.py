import pytest

from aios.gui_shell import (
    COMPOSITORS,
    EVENT_TYPES,
    REQUEST_TYPES,
    GuiShellError,
    encode_request,
    needs_confirmation,
    parse_event,
    render_autostart_unit,
    render_confirm_prompt,
    render_kiosk_command,
    render_message,
    render_snapshots,
    render_weston_ini,
)


def test_constants() -> None:
    assert REQUEST_TYPES == frozenset({"chat", "confirm", "snapshots_list", "rollback"})
    assert EVENT_TYPES == frozenset({"message", "action", "confirm_prompt", "snapshots", "error"})
    assert COMPOSITORS == frozenset({"cage", "weston"})


def test_needs_confirmation() -> None:
    for tool in ("packages", "kmod", "ebpf", "kbuild"):
        assert needs_confirmation(tool) is True
    assert needs_confirmation("files", {"op": "write"}) is True
    assert needs_confirmation("files", {"op": "delete"}) is True
    assert needs_confirmation("files", {"op": "chmod"}) is True
    assert needs_confirmation("files", {"op": "read"}) is False
    assert needs_confirmation("files") is False
    assert needs_confirmation("shell") is False
    with pytest.raises(GuiShellError):
        needs_confirmation("unknown-tool")


def test_encode_request() -> None:
    assert encode_request("chat", content="  Привет  ") == {"type": "chat", "content": "Привет"}
    assert encode_request("confirm", action_id="a1", accepted=True) == {
        "type": "confirm",
        "action_id": "a1",
        "accepted": True,
    }
    assert encode_request("snapshots_list") == {"type": "snapshots_list"}
    assert encode_request("rollback", name="aios-before") == {"type": "rollback", "name": "aios-before"}
    with pytest.raises(GuiShellError):
        encode_request("chat", content="   ")
    with pytest.raises(GuiShellError):
        encode_request("confirm", action_id="a1", accepted="yes")
    with pytest.raises(GuiShellError):
        encode_request("ping")


def test_parse_event_and_render_message() -> None:
    src = {"type": "message", "role": "assistant", "content": "Готово", "extra": 1}
    ev = parse_event(src)
    assert ev["type"] == "message" and ev["role"] == "assistant" and ev["content"] == "Готово"
    src["content"] = "изменён"
    assert ev["content"] == "Готово"
    text = render_message(ev)
    assert "assistant" in text and "Готово" in text
    with pytest.raises(GuiShellError):
        parse_event({"type": "message", "role": "root", "content": "x"})
    with pytest.raises(GuiShellError):
        render_message({"type": "error", "message": "нет"})


def test_confirm_and_snapshots_render() -> None:
    prompt = parse_event(
        {"type": "confirm_prompt", "action_id": "a1", "tool": "packages", "summary": "установить btrfs-progs"}
    )
    text = render_confirm_prompt(prompt)
    low = text.lower()
    assert "packages" in text
    assert "установить btrfs-progs" in text
    assert "подтвер" in low or "подтверд" in low
    assert "да" in low and "нет" in low
    action = parse_event(
        {
            "type": "action",
            "action_id": "a2",
            "tool": "shell",
            "summary": "ls",
            "needs_confirm": False,
        }
    )
    with pytest.raises(GuiShellError):
        render_confirm_prompt(action)
    items = [{"name": "@snapshots/aios-1", "id": 1}, {"name": "@snapshots/aios-2"}]
    view = render_snapshots(items)
    assert "@snapshots/aios-1" in view and "@snapshots/aios-2" in view
    assert "откат" in view.lower() or "rollback" in view.lower()
    empty = render_snapshots([])
    assert empty.strip()
    with pytest.raises(GuiShellError):
        render_snapshots([{"id": 1}])


def test_kiosk_and_autostart() -> None:
    assert render_kiosk_command(compositor="cage", app="/usr/bin/aios-chat") == [
        "cage",
        "-s",
        "--",
        "/usr/bin/aios-chat",
    ]
    weston = render_kiosk_command(compositor="weston", app="/usr/bin/aios-chat")
    assert weston[0] == "weston"
    assert weston[-1] == "/usr/bin/aios-chat"
    assert "--" in weston
    assert any("kiosk" in a for a in weston)
    ini = render_weston_ini(app="/usr/bin/aios-chat")
    assert "kiosk" in ini.lower()
    assert "/usr/bin/aios-chat" in ini
    unit = render_autostart_unit(compositor="cage", app="/usr/bin/aios-chat")
    assert "[Unit]" in unit and "[Service]" in unit and "[Install]" in unit
    assert "ExecStart=cage -s -- /usr/bin/aios-chat" in unit
    assert "WantedBy=graphical.target" in unit
    assert "Description=" in unit
    with pytest.raises(GuiShellError):
        render_kiosk_command(compositor="gnome", app="/usr/bin/aios-chat")
    with pytest.raises(GuiShellError):
        render_autostart_unit(compositor="cage", app="  ")

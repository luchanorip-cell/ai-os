import pytest

from aios.gui import (
    COMPOSITORS,
    REQUIRED_DRM,
    GuiWaylandError,
    kiosk_command,
    plan_build_compositor,
    plan_initramfs_gui,
    render_session_script,
    render_status_panel,
    validate_kernel_fragment,
)


def test_constants_and_fragment() -> None:
    assert COMPOSITORS == frozenset({"cage", "weston"})
    assert "CONFIG_DRM_SIMPLEDRM" in REQUIRED_DRM
    text = "\n".join(f"{k}=y" for k in sorted(REQUIRED_DRM))
    assert validate_kernel_fragment(text) == []
    errs = validate_kernel_fragment("CONFIG_DRM=y\n")
    assert len(errs) >= 1


def test_build_and_initramfs() -> None:
    cmds = plan_build_compositor(compositor="weston", src="/src/weston", prefix="/opt/gui", jobs=2)
    flat = " ".join(" ".join(c) for c in cmds).lower()
    assert "meson" in flat or "cmake" in flat
    assert "ninja" in flat or "--build" in flat
    assert "/opt/gui" in flat
    assert "mesa" in flat or "llvmpipe" in flat or "gles" in flat
    inst = plan_initramfs_gui(compositor="cage", staging_dir="/tmp/initrd")
    inst_flat = " ".join(" ".join(c) for c in inst)
    assert "/tmp/initrd/usr/bin/cage" in inst_flat
    with pytest.raises(GuiWaylandError):
        plan_build_compositor(compositor="gnome", src="/s", prefix="/p")


def test_kiosk_and_session() -> None:
    assert kiosk_command(compositor="cage", app="/usr/bin/aios-chat-ui") == [
        "cage",
        "-s",
        "--",
        "/usr/bin/aios-chat-ui",
    ]
    weston = kiosk_command(compositor="weston", app="/usr/bin/aios-chat-ui")
    assert weston[0] == "weston" and weston[-1] == "/usr/bin/aios-chat-ui"
    assert "--" in weston and any("kiosk" in a for a in weston)
    script = render_session_script(compositor="cage", app="/usr/bin/aios-chat-ui", fallback_tty=True)
    assert script.startswith("#!/bin/sh")
    assert "cage" in script and "/usr/bin/aios-chat-ui" in script
    assert "aios-chat" in script
    with pytest.raises(GuiWaylandError):
        render_session_script(compositor="cage", app="")


def test_status_panel() -> None:
    text = render_status_panel(
        kernel="6.18.65-aios",
        model="Qwen3-Next-80B-A3B-Instruct",
        model_ok=True,
        memory="7.2 GiB",
        snapshots=["aios-20261128-120000-boot"],
    )
    assert "6.18.65-aios" in text
    assert "Qwen3-Next-80B-A3B-Instruct" in text
    assert "7.2 GiB" in text
    assert "aios-20261128-120000-boot" in text
    low = text.lower()
    assert "подключ" in low or "ок" in low
    empty = render_status_panel(
        kernel="6.18.65-aios", model="none", model_ok=False, memory="1 GiB", snapshots=[]
    )
    elow = empty.lower()
    assert "не подключ" in elow or "нет" in elow
    assert "снапш" in elow or "снимк" in elow

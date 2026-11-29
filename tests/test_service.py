import pytest

from aios.service import (
    ServiceError,
    parse_unit,
    render_initramfs_hook,
    render_systemd_unit,
    validate_unit,
)


def test_unit_defaults_and_parse() -> None:
    text = render_systemd_unit(exec_start="/usr/bin/aiosd --config /etc/aios.yaml")
    parsed = parse_unit(text)
    assert "Unit" in parsed and "Service" in parsed and "Install" in parsed
    assert parsed["Service"]["Type"] == "simple"
    assert parsed["Service"]["User"] == "root"
    assert parsed["Service"]["Restart"] == "on-failure"
    assert parsed["Service"]["ExecStart"] == "/usr/bin/aiosd --config /etc/aios.yaml"
    assert parsed["Install"]["WantedBy"] == "multi-user.target"
    assert "network-online.target" in parsed["Unit"]["After"]
    assert "local-fs.target" in parsed["Unit"]["After"]
    assert parsed["Unit"]["Wants"] == "network-online.target"
    assert "Description" in parsed["Unit"] and parsed["Unit"]["Description"].strip()
    assert validate_unit(text) == []


def test_unit_custom_after() -> None:
    text = render_systemd_unit(exec_start="/usr/bin/aiosd", after=["foo.service"])
    assert parse_unit(text)["Unit"]["After"] == "foo.service"


def test_empty_exec() -> None:
    with pytest.raises(ServiceError):
        render_systemd_unit(exec_start="  ")


def test_validate_detects_problems() -> None:
    bad = "[Unit]\nDescription=x\n[Service]\nType=forking\nUser=nobody\nExecStart=\n[Install]\nWantedBy=graphical.target\n"
    errs = validate_unit(bad)
    assert len(errs) >= 3


def test_parse_errors() -> None:
    with pytest.raises(ServiceError):
        parse_unit("ExecStart=/bin/true\n")
    with pytest.raises(ServiceError):
        parse_unit("[Service]\njust-a-line\n")


def test_hook() -> None:
    hook = render_initramfs_hook(engine_cmd="llama-server --host 127.0.0.1", daemon_cmd="/usr/bin/aiosd")
    assert hook.startswith("#!/bin/sh")
    assert "llama-server --host 127.0.0.1" in hook
    assert "/usr/bin/aiosd" in hook
    low = hook.lower()
    assert "кольц" in low or "ring 0" in low or "ядре" in low or "ядро" in low
    with pytest.raises(ServiceError):
        render_initramfs_hook(engine_cmd="", daemon_cmd="x")

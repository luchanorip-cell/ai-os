"""устойчивость сети — запасные DNS в resolv.conf, повторы запросов к удалённой модели и apk."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AIOS_LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"
SCRIPT = ROOT / "scripts/build-image/rootfs/usr/share/udhcpc/default.script"


def run_script(tmp_path, dns):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "ip").write_text("#!/bin/sh\nexit 0\n")
    (bindir / "ip").chmod(0o755)
    etc = tmp_path / "etc"
    etc.mkdir(exist_ok=True)
    body = SCRIPT.read_text().replace("/aios/sysroot/etc", "@SYS@").replace("/etc/resolv.conf", str(etc / "resolv.conf")) \
        .replace("@SYS@", str(tmp_path / "sysroot/etc")).replace("/dev/kmsg", "/dev/null")
    (tmp_path / "s.sh").write_text(body)
    (tmp_path / "sysroot/etc").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", interface="eth0", ip="10.0.0.5", mask="24",
               router="10.0.0.1", dns=dns)
    subprocess.run(["sh", str(tmp_path / "s.sh"), "bound"], check=True, env=env)
    return (etc / "resolv.conf").read_text(), (tmp_path / "sysroot/etc/resolv.conf").read_text()


def test_resolv_conf_has_fallbacks_and_short_timeouts(tmp_path):
    rc, sys_rc = run_script(tmp_path, "10.0.2.3")
    assert rc.splitlines() == ["nameserver 10.0.2.3", "nameserver 77.88.8.8", "nameserver 1.1.1.1",
                               "options timeout:2 attempts:3"]
    assert sys_rc == rc  # sysroot рабочего стола обновляется при продлении аренды


def test_resolv_conf_max_three_no_duplicates(tmp_path):
    rc, _ = run_script(tmp_path, "1.1.1.1 8.8.8.8 9.9.9.9")
    assert [ln for ln in rc.splitlines() if ln.startswith("nameserver")] == \
        ["nameserver 1.1.1.1", "nameserver 8.8.8.8", "nameserver 9.9.9.9"]


@pytest.fixture()
def daemon(tmp_path, monkeypatch):
    sys.path.insert(0, str(AIOS_LIB))
    spec = importlib.util.spec_from_file_location("aiosd_net_test", AIOS_LIB / "aiosd.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "RUN", str(tmp_path))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    d = m.Daemon()
    d.cfg.setdefault("engine", {})["backend"] = "openai"
    d.cfg["engine"]["openai"] = {"model": "free", "base_url": "http://127.0.0.1:9/v1"}
    return d


def test_remote_model_retries_transient_errors(daemon):
    calls = []

    def flaky(url, body, headers, timeout):
        calls.append(timeout)
        if len(calls) < 3:
            raise ConnectionResetError("reset by peer") if len(calls) == 1 else OSError("HTTP 502: bad gateway")
        return {"choices": [{"message": {"content": "ok"}}]}
    daemon.cancel.post_json = flaky
    assert daemon.post_with_retry({})["choices"][0]["message"]["content"] == "ok"
    assert calls == [120, 120, 120]


def test_no_retry_on_client_error_or_local(daemon):
    n = []

    def bad(url, body, headers, timeout):
        n.append(1)
        raise OSError("HTTP 401: unauthorized")
    daemon.cancel.post_json = bad
    with pytest.raises(OSError):
        daemon.post_with_retry({})
    assert len(n) == 1
    daemon.cfg["engine"]["backend"] = "builtin"
    n.clear()
    daemon.cancel.post_json = lambda *a, **k: (n.append(1), (_ for _ in ()).throw(ConnectionResetError()))
    with pytest.raises(ConnectionResetError):
        daemon.post_with_retry({})
    assert len(n) == 1


def test_apk_retry_pattern(daemon):
    import re
    src = (AIOS_LIB / "aiosd.py").read_text()
    pat = re.search(r'NET_FLAKY = re.compile\((.*?)re.I\)', src, re.S)
    assert pat and "for attempt in range(3):" in src
    flaky = type(daemon).__init__.__globals__["NET_FLAKY"]
    assert flaky.search("WARNING: updating https://x: Operation timed out")
    assert flaky.search("DNS: transient error (try again later)")
    assert not flaky.search("OK: 900 MiB in 400 packages")

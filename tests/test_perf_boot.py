import json
import re

import pytest

from aios import perf_boot as pb

CYR = re.compile("[А-Яа-яЁё]")
GIB = 1024 ** 3

LOG = """[    0.000000] Linux version 6.18.65-aios
[    0.812345] Run /init as init process
AIOS-MARK aiosd-start 1.5
[   2.0] noise
AIOS-MARK engine-start 1.6
AIOS-MARK chat-ready 3.2
AIOS-MARK engine-ready 9.9
AIOS-MARK chat-ready 4.0
"""


def test_constants():
    assert pb.BOOT_BUDGET_S == 5.0
    assert pb.PHASES == [("kernel", "init", 1.0), ("init", "aiosd-start", 1.0), ("aiosd-start", "chat-ready", 3.0)]
    assert pb.REQUIRED_SERVICES == ["aiosd", "udevd", "llama-server"]
    assert "webchat" in pb.OPTIONAL_SERVICES and len(pb.OPTIONAL_SERVICES) == 7


def test_parse_timeline():
    s = pb.parse_boot_timeline(LOG)
    assert s == {"kernel": 0.0, "init": 0.812345, "aiosd-start": 1.5, "engine-start": 1.6, "chat-ready": 3.2, "engine-ready": 9.9}
    assert pb.parse_boot_timeline("") == {"kernel": 0.0}
    junk = "AIOS-MARK chat-ready abc\nAIOS-MARK chat-ready -1\nAIOS-MARK Bad_Stage 1\n[  x] Run /init as init process\nAIOS-MARK gui-ready 2.5\n"
    assert pb.parse_boot_timeline(junk) == {"kernel": 0.0, "gui-ready": 2.5}
    assert pb.parse_boot_timeline("<6>[   12.5] Run /init as init process")["init"] == 12.5
    assert pb.parse_boot_timeline("pre: AIOS-MARK engine-ready 7.0")["engine-ready"] == 7.0


def stages(**o):
    s = {"kernel": 0.0, "init": 0.8, "aiosd-start": 1.5, "chat-ready": 3.2, "engine-ready": 20.0}
    s.update(o)
    return s


def test_budget_ok():
    r = pb.check_budget(stages())
    assert r["ok"] and r["total"] == 3.2 and r["missing"] == [] and r["problems"] == [] and r["chat_independent_of_engine"] is True
    assert [p["name"] for p in r["phases"]] == ["kernel->init", "init->aiosd-start", "aiosd-start->chat-ready"]
    assert r["phases"][0] == {"name": "kernel->init", "start": 0.0, "end": 0.8, "duration": 0.8, "budget": 1.0, "ok": True}
    assert r["phases"][2]["duration"] == 1.7 and r["slowest"] == "aiosd-start->chat-ready"


def test_budget_boundaries():
    r = pb.check_budget(stages(init=1.0, **{"aiosd-start": 2.0, "chat-ready": 5.0}))
    assert r["ok"] and r["total"] == 5.0
    r = pb.check_budget(stages(init=1.001))
    assert not r["ok"] and r["phases"][0]["ok"] is False and r["problems"] and all(CYR.search(p) for p in r["problems"])
    r = pb.check_budget(stages(**{"chat-ready": 5.001, "aiosd-start": 2.0}))
    assert not r["ok"] and r["total"] == 5.001


def test_budget_scaling():
    r = pb.check_budget(stages(), budget_s=10.0)
    assert r["phases"][0]["budget"] == 2.0 and r["phases"][2]["budget"] == 6.0
    r = pb.check_budget(stages(), budget_s=2.5)
    assert r["phases"][2]["budget"] == 1.5 and not r["ok"]
    for b in (0, -1):
        with pytest.raises(pb.PerfError):
            pb.check_budget(stages(), budget_s=b)


def test_budget_missing_and_order():
    s = stages()
    del s["init"]
    r = pb.check_budget(s)
    assert not r["ok"] and r["missing"] == ["init"] and r["phases"][0]["duration"] is None and r["phases"][1]["duration"] is None
    assert r["phases"][0]["ok"] is False and r["total"] == 3.2
    s = stages()
    del s["chat-ready"]
    r = pb.check_budget(s)
    assert not r["ok"] and r["total"] is None and r["missing"] == ["chat-ready"] and r["phases"][2]["duration"] is None
    r = pb.check_budget(stages(**{"aiosd-start": 0.5}))
    assert r["phases"][1]["duration"] is None and r["problems"] and not r["ok"]


def test_chat_must_not_wait_for_engine():
    r = pb.check_budget(stages(**{"engine-ready": 3.0}))
    assert r["chat_independent_of_engine"] is False and not r["ok"] and r["problems"]
    r = pb.check_budget(stages(**{"engine-ready": 3.2}))
    assert r["chat_independent_of_engine"] is True and r["ok"]
    s = stages()
    del s["engine-ready"]
    assert pb.check_budget(s)["chat_independent_of_engine"] is True and pb.check_budget(s)["ok"]


def test_build_cmdline():
    r = pb.build_cmdline("baremetal")
    assert r["cmdline"] == "quiet loglevel=3 nowatchdog transparent_hugepage=madvise aios.mode=normal" and r["warnings"] == []
    r = pb.build_cmdline("vm", serial=True)
    assert r["cmdline"] == ("quiet loglevel=3 nowatchdog transparent_hugepage=madvise aios.mode=normal tsc=reliable "
                            "console=tty0 console=ttyS0,115200")
    r = pb.build_cmdline("vm", unsafe_mitigations_off=True)
    assert r["cmdline"].endswith("tsc=reliable mitigations=off") and r["warnings"] and CYR.search(r["warnings"][0])
    with pytest.raises(pb.PerfError):
        pb.build_cmdline("cloud")


def test_validate_cmdline():
    for prof in ("vm", "baremetal"):
        for serial in (False, True):
            assert pb.validate_cmdline(pb.build_cmdline(prof, serial=serial)["cmdline"]) == []
    for bad in ("quiet init=/bin/sh", "single", "emergency", "debug quiet", "rd.break=pre-mount", "quiet quiet", "a=1 a=2", "", "x" * 2049):
        errs = pb.validate_cmdline(bad)
        assert errs and all(CYR.search(e) for e in errs), bad
    for unsafe in ("mitigations=off", "nospectre_v2", "nopti", "spectre_v2=off", "spec_store_bypass_disable=off"):
        assert pb.validate_cmdline("quiet " + unsafe)
        assert pb.validate_cmdline("quiet " + unsafe, allow_unsafe=True) == []
    assert pb.validate_cmdline("console=tty0 console=ttyS0,115200") == []
    unsafe_built = pb.build_cmdline("vm", unsafe_mitigations_off=True)["cmdline"]
    assert pb.validate_cmdline(unsafe_built) and pb.validate_cmdline(unsafe_built, allow_unsafe=True) == []


def test_audit_services():
    ok = pb.audit_services(["aiosd", "udevd", "llama-server", "webchat", "labwc", "aiosd"])
    assert ok == {"ok": True, "count": 5, "extra": [], "missing": []}
    r = pb.audit_services(["aiosd", "sshd", "cron", "avahi"])
    assert r["ok"] is False and r["missing"] == ["llama-server", "udevd"] and r["extra"] == ["avahi", "cron", "sshd"] and r["count"] == 4
    assert pb.audit_services([]) == {"ok": False, "count": 0, "extra": [], "missing": ["aiosd", "llama-server", "udevd"]}


def test_zram():
    z = pb.plan_zram(16 * GIB)
    assert z["size_bytes"] == 8 * GIB and z["algo"] == "zstd" and z["priority"] == 100
    assert z["commands"] == [["modprobe", "zram"], ["zramctl", "--find", "--size", str(8 * GIB), "--algorithm", "zstd"],
                             ["mkswap", "/dev/zram0"], ["swapon", "--priority", "100", "/dev/zram0"]]
    assert z["sysctl"] == {"vm.swappiness": 100, "vm.page-cluster": 0}
    assert pb.plan_zram(4 * GIB, algo="lz4")["size_bytes"] == 2 * GIB
    assert pb.plan_zram(GIB)["size_bytes"] == GIB // 2
    assert pb.plan_zram(128 * GIB)["size_bytes"] == 8 * GIB
    for kw in (dict(ram_bytes=GIB - 1), dict(ram_bytes=GIB, algo="gzip")):
        with pytest.raises(pb.PerfError):
            pb.plan_zram(**kw)


def test_render_sysctl():
    assert pb.render_sysctl({"vm.swappiness": 100, "vm.page-cluster": 0}) == "vm.page-cluster = 0\nvm.swappiness = 100\n"
    assert pb.render_sysctl({"kernel.x_y": "a", "vm.swappiness": 1}) == "kernel.x_y = a\nvm.swappiness = 1\n"
    assert pb.render_sysctl({}) == ""
    for bad in ({"VM.x": 1}, {"a b": 1}, {"a": "x\ny"}, {"a": 1.5}):
        with pytest.raises(pb.PerfError):
            pb.render_sysctl(bad)


def test_main(tmp_path, capsys):
    f = tmp_path / "boot.log"
    f.write_text("[ 0.7] Run /init as init process\nAIOS-MARK aiosd-start 1.2\nAIOS-MARK chat-ready 3.0\n", encoding="utf-8")
    assert pb.main(["check", "--file", str(f)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["total"] == 3.0
    assert pb.main(["check", "--file", str(f), "--budget", "2.0"]) == 1
    capsys.readouterr()
    assert pb.main(["check", "--file", str(tmp_path / "none")]) == 2
    assert pb.main(["check", "--file", str(f), "--budget", "0"]) == 2
    assert pb.main(["nope"]) == 2

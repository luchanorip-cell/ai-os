import json
import re

import pytest

from aios import vmtest as vm

CYR = re.compile("[А-Яа-яЁё]")

LIVE = """noise
AIOS-MARK kernel 0.5
\rAIOS-MARK initramfs 1.2
[ 3.0] AIOS-MARK live-ready 4.8
AIOS-MARK installer-started 5.5
"""

INSTALL = """AIOS-MARK kernel 0.5
AIOS-MARK initramfs 1.2
AIOS-MARK live-ready 4.8
AIOS-MARK installer-started 5.5
AIOS-MARK install-progress 10 10.0
AIOS-MARK install-progress 55 20.0
AIOS-MARK install-progress 100 30.0
AIOS-MARK install-done 31.0
AIOS-MARK reboot 32.0
AIOS-MARK kernel 36.0
AIOS-MARK installed-boot 36.4
AIOS-MARK chat-ready 39.5
"""


def test_constants():
    assert vm.STAGES == ["kernel", "initramfs", "live-ready", "installer-started", "install-done", "reboot", "installed-boot", "chat-ready"]
    assert vm.BOOT_BUDGET_S == 5.0
    assert vm.SCENARIOS["live"] == ["kernel", "initramfs", "live-ready", "installer-started"]
    assert vm.SCENARIOS["install"][-3:] == ["kernel", "installed-boot", "chat-ready"]


def kw(**o):
    d = dict(iso="/i/a.iso", disk="/d/x.qcow2", ovmf_code="/o/CODE.fd", ovmf_vars="/o/VARS.fd", serial_log="/l/s.log")
    d.update(o)
    return d


def test_qemu_argv():
    a = vm.qemu_argv(**kw())
    assert a[0] == "qemu-system-x86_64"
    s = " ".join(a)
    for frag in ("-machine q35", "-m 4096", "-smp 4", "-accel kvm", "-drive if=pflash,format=raw,readonly=on,file=/o/CODE.fd",
                 "-drive if=pflash,format=raw,file=/o/VARS.fd", "-drive file=/i/a.iso,media=cdrom,readonly=on",
                 "-drive file=/d/x.qcow2,if=virtio,format=qcow2", "-boot order=dc", "-serial file:/l/s.log",
                 "-display none", "-netdev user,id=n0", "-device virtio-net-pci,netdev=n0"):
        assert frag in s, frag
    b = vm.qemu_argv(**kw(accel="tcg", memory_mb=2048, cpus=1, display="gtk"))
    assert "-accel tcg" in " ".join(b) and "-display gtk" in " ".join(b)


@pytest.mark.parametrize("bad", [dict(accel="xen"), dict(display="vnc"), dict(memory_mb=2047), dict(cpus=0),
                                 dict(iso=""), dict(disk="a,b"), dict(serial_log="")])
def test_qemu_argv_bad(bad):
    with pytest.raises(vm.VmTestError):
        vm.qemu_argv(**kw(**bad))


def test_qemu_img():
    assert vm.qemu_img_argv("/d/x.qcow2", 32) == ["qemu-img", "create", "-f", "qcow2", "/d/x.qcow2", "32G"]
    for p, n in (("/d", 7), ("/d", 4097), ("", 32)):
        with pytest.raises(vm.VmTestError):
            vm.qemu_img_argv(p, n)


def test_parse_log():
    ev = vm.parse_serial_log(LIVE)
    assert [e["stage"] for e in ev] == ["kernel", "initramfs", "live-ready", "installer-started"]
    assert ev[2]["t"] == 4.8 and isinstance(ev[0]["t"], float)
    assert vm.parse_serial_log("") == []
    junk = "AIOS-MARK nope 1.0\nAIOS-MARK kernel abc\nAIOS-MARK install-progress 101 3.0\nAIOS-MARK install-progress x 3.0\nAIOS-MARK kernel 2.0\n"
    ev = vm.parse_serial_log(junk)
    assert [e["stage"] for e in ev] == ["kernel"]
    p = vm.parse_serial_log("AIOS-MARK install-progress 42 31.7\n")[0]
    assert p == {"stage": "install-progress", "t": 31.7, "percent": 42}


def test_verdict_live_ok():
    r = vm.verdict(vm.parse_serial_log(LIVE), scenario="live")
    assert r["ok"] and r["missing"] == [] and not r["out_of_order"]
    assert r["boot_to_chat_s"] is None and r["budget_ok"] and r["progress_monotonic"] and r["problems"] == []


def test_verdict_live_missing():
    ev = vm.parse_serial_log("AIOS-MARK kernel 0.5\nAIOS-MARK initramfs 1.0\n")
    r = vm.verdict(ev, scenario="live")
    assert not r["ok"] and r["missing"] == ["live-ready", "installer-started"]
    assert r["problems"] and all(CYR.search(x) for x in r["problems"])


def test_verdict_install_ok_and_budget():
    ev = vm.parse_serial_log(INSTALL)
    r = vm.verdict(ev, scenario="install")
    assert r["boot_to_chat_s"] == 3.5 and r["budget_ok"] and r["ok"] and r["progress_monotonic"]
    r = vm.verdict(ev, scenario="install", budget_s=3.0)
    assert not r["budget_ok"] and not r["ok"] and r["problems"]
    r = vm.verdict(ev, scenario="install", budget_s=3.5)
    assert r["budget_ok"]


def test_verdict_install_no_chat_and_order():
    text = INSTALL.replace("AIOS-MARK chat-ready 39.5\n", "")
    r = vm.verdict(vm.parse_serial_log(text), scenario="install")
    assert not r["ok"] and r["missing"] == ["chat-ready"] and r["boot_to_chat_s"] is None and not r["budget_ok"]
    swapped = "AIOS-MARK initramfs 1.0\nAIOS-MARK kernel 2.0\nAIOS-MARK live-ready 3.0\nAIOS-MARK installer-started 4.0\n"
    r = vm.verdict(vm.parse_serial_log(swapped), scenario="live")
    assert not r["ok"] and r["out_of_order"] is True


def test_verdict_progress_not_monotonic():
    text = INSTALL.replace("install-progress 55 20.0", "install-progress 5 20.0")
    r = vm.verdict(vm.parse_serial_log(text), scenario="install")
    assert r["progress_monotonic"] is False and not r["ok"]


def test_verdict_unknown_scenario():
    with pytest.raises(vm.VmTestError):
        vm.verdict([], scenario="x")


def test_hyperv_script():
    s = vm.hyperv_script(name="aios-test", iso="D:\\aios\\aios.iso", vhd_path="D:\\aios\\vm\\t.vhdx")
    for frag in ("New-VM", "-Generation 2", "-MemoryStartupBytes 4GB", "-Count 4", "Add-VMDvdDrive", "D:\\aios\\aios.iso",
                 "New-VHD", "-Dynamic", "-EnableSecureBoot Off", "-FirstBootDevice", '-SwitchName "Default Switch"',
                 "Set-VMComPort", "\\\\.\\pipe\\aios-test"):
        assert frag in s, frag
    for forbidden in ("Remove-VM", "Format-", "Remove-Item", "Stop-Computer"):
        assert forbidden not in s
    s2 = vm.hyperv_script(name="a", iso="i", vhd_path="v", pipe="mypipe")
    assert "\\\\.\\pipe\\mypipe" in s2


@pytest.mark.parametrize("bad", [dict(name="bad name"), dict(name=""), dict(name="x" * 33), dict(memory_gb=1), dict(cpus=0),
                                 dict(iso='a"b'), dict(vhd_path="a;b"), dict(switch="a$b"), dict(iso="a`b"), dict(iso="a\nb")])
def test_hyperv_bad(bad):
    args = dict(name="n", iso="i.iso", vhd_path="v.vhdx")
    args.update(bad)
    with pytest.raises(vm.VmTestError):
        vm.hyperv_script(**args)


def test_main(tmp_path, capsys):
    f = tmp_path / "s.log"
    f.write_text(INSTALL, encoding="utf-8")
    assert vm.main(["check-log", "--file", str(f), "--scenario", "install"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["boot_to_chat_s"] == 3.5
    assert vm.main(["check-log", "--file", str(f), "--scenario", "install", "--budget", "1.0"]) == 1
    capsys.readouterr()
    assert vm.main(["check-log", "--file", str(f), "--scenario", "zzz"]) == 2
    assert vm.main(["check-log", "--file", str(tmp_path / "none"), "--scenario", "live"]) == 2

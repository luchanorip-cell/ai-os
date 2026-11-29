import pytest

from aios.qemulab import LAB_ONLY_TOOLS, LabError, assert_lab_isolation, build_qemu_lab_cmd


def base_lab(**overrides):
    lab = {
        "qemu_binary": "qemu-system-x86_64",
        "disk_image": "/var/lib/aios/lab/lab.qcow2",
        "memory_mib": 4096,
        "cpus": 2,
        "ssh_host_port": 2222,
    }
    lab.update(overrides)
    return lab


def test_lab_only_set() -> None:
    assert LAB_ONLY_TOOLS == frozenset({"kmod", "ebpf", "kbuild"})


def test_cmd_with_ssh() -> None:
    cmd = build_qemu_lab_cmd(base_lab())
    assert cmd == [
        "qemu-system-x86_64",
        "-enable-kvm",
        "-cpu",
        "host",
        "-smp",
        "2",
        "-m",
        "4096",
        "-drive",
        "file=/var/lib/aios/lab/lab.qcow2,if=virtio,format=qcow2",
        "-netdev",
        "user,id=net0,hostfwd=tcp::2222-:22",
        "-device",
        "virtio-net-pci,netdev=net0",
        "-nographic",
    ]


def test_cmd_without_ssh_and_extra() -> None:
    lab = base_lab()
    del lab["ssh_host_port"]
    lab["extra_args"] = ["-serial", "mon:stdio"]
    cmd = build_qemu_lab_cmd(lab)
    assert "hostfwd=" not in " ".join(cmd)
    assert "user,id=net0" in cmd
    assert cmd[-3:] == ["-nographic", "-serial", "mon:stdio"]


def test_disable_kvm() -> None:
    cmd = build_qemu_lab_cmd(base_lab(enable_kvm=False, extra_args=[]))
    assert "-enable-kvm" not in cmd
    assert cmd[0:3] == ["qemu-system-x86_64", "-cpu", "host"]


def test_invalid_memory() -> None:
    with pytest.raises(LabError):
        build_qemu_lab_cmd(base_lab(memory_mib=64))
    with pytest.raises(LabError):
        build_qemu_lab_cmd({"qemu_binary": "qemu-system-x86_64"})


def test_isolation() -> None:
    assert assert_lab_isolation("files", "host") is None
    assert assert_lab_isolation("kmod", "lab") is None
    with pytest.raises(LabError):
        assert_lab_isolation("kmod", "host")
    with pytest.raises(LabError):
        assert_lab_isolation("ebpf", None)
    with pytest.raises(LabError):
        assert_lab_isolation("kbuild", "somewhere")

import re

import pytest

from aios.boot_image import (
    KERNEL_SERIES,
    REQUIRED_KCONFIG,
    BootImageError,
    parse_kconfig_fragment,
    plan_efi_iso,
    plan_initramfs,
    render_hyperv_boot_vm,
    render_initramfs_init,
    render_kernel_fragment,
    validate_kernel_fragment,
)


def test_constants() -> None:
    assert KERNEL_SERIES == "6.18"
    expected = {
        "CONFIG_BTRFS_FS",
        "CONFIG_EFI",
        "CONFIG_EFI_STUB",
        "CONFIG_EFI_PARTITION",
        "CONFIG_VFAT_FS",
        "CONFIG_VIRTIO",
        "CONFIG_VIRTIO_PCI",
        "CONFIG_VIRTIO_BLK",
        "CONFIG_VIRTIO_NET",
        "CONFIG_HYPERV",
        "CONFIG_HYPERV_STORAGE",
        "CONFIG_HYPERV_NET",
        "CONFIG_VIRTUALIZATION",
        "CONFIG_KVM",
        "CONFIG_KVM_INTEL",
        "CONFIG_KVM_AMD",
    }
    assert set(REQUIRED_KCONFIG) == expected
    assert all(v == "y" for v in REQUIRED_KCONFIG.values())


def test_kernel_fragment_roundtrip() -> None:
    text = render_kernel_fragment()
    assert "6.18" in text
    parsed = parse_kconfig_fragment(text)
    for key, value in REQUIRED_KCONFIG.items():
        assert parsed[key] == value
        assert f"{key}={value}" in text
    assert validate_kernel_fragment(text) == []
    extra = render_kernel_fragment(extra={"CONFIG_DEBUG_FS": "y", "CONFIG_KVM": "y"})
    assert "CONFIG_DEBUG_FS=y" in extra
    with pytest.raises(BootImageError):
        render_kernel_fragment(extra={"NOT_CONFIG": "y"})
    with pytest.raises(BootImageError):
        render_kernel_fragment(extra={"CONFIG_FOO": "maybe"})


def test_parse_and_validate() -> None:
    text = "# comment\nCONFIG_BTRFS_FS=y\n# CONFIG_FOO is not set\nCONFIG_BAR=\"baz\"\n"
    parsed = parse_kconfig_fragment(text)
    assert parsed["CONFIG_FOO"] == "n"
    assert parsed["CONFIG_BAR"] == "baz"
    errs = validate_kernel_fragment("CONFIG_BTRFS_FS=y\n")
    assert len(errs) >= 1
    with pytest.raises(BootImageError):
        parse_kconfig_fragment("this-is-not-kconfig\n")


def test_initramfs_init() -> None:
    hook = render_initramfs_init(
        engine_cmd="llama-server --host 127.0.0.1",
        daemon_cmd="/usr/bin/aiosd --config /etc/aios.yaml",
        root_dev="/dev/sda2",
    )
    assert hook.startswith("#!/bin/sh")
    assert "/dev/sda2" in hook
    assert "subvol=@" in hook
    assert "btrfs" in hook.lower()
    eng = hook.find("llama-server --host 127.0.0.1")
    dae = hook.find("/usr/bin/aiosd --config /etc/aios.yaml")
    assert 0 <= eng < dae
    assert re.search(r"\bexec\b", hook) and "/usr/bin/aiosd --config /etc/aios.yaml" in hook
    low = hook.lower()
    assert "кольц" in low or "ring 0" in low or "ядре" in low or "ядро" in low
    assert "ubuntu" not in low
    assert "rm -rf /" not in hook
    with pytest.raises(BootImageError):
        render_initramfs_init(engine_cmd="", daemon_cmd="/usr/bin/aiosd")


def test_plan_initramfs() -> None:
    cmds = plan_initramfs(
        output="/tmp/initrd.img",
        kernel_version="6.18.2",
        init_path="/tmp/init",
        staging_dir="/tmp/initrd",
    )
    assert cmds[0] == ["mkdir", "-p", "/tmp/initrd"]
    assert cmds[1] == ["cp", "/tmp/init", "/tmp/initrd/init"]
    assert cmds[2] == ["chmod", "0755", "/tmp/initrd/init"]
    rest = " ".join(" ".join(c) for c in cmds[3:])
    assert "cpio" in rest and "gzip" in rest
    assert "/tmp/initrd.img" in rest
    with pytest.raises(BootImageError):
        plan_initramfs(output="/tmp/x", kernel_version="6.17.0", init_path="/t/i", staging_dir="/t/s")
    with pytest.raises(BootImageError):
        plan_initramfs(output="", kernel_version="6.18", init_path="/t/i", staging_dir="/t/s")


def test_plan_efi_iso() -> None:
    cmds = plan_efi_iso(
        output="/tmp/aios.iso",
        kernel="/tmp/vmlinuz",
        initramfs="/tmp/initrd.img",
        work_dir="/tmp/iso",
        label="AIOS",
    )
    assert cmds[0] == ["mkdir", "-p", "/tmp/iso/EFI/BOOT"]
    assert cmds[1] == ["cp", "/tmp/vmlinuz", "/tmp/iso/EFI/BOOT/BOOTX64.EFI"]
    assert cmds[2] == ["cp", "/tmp/initrd.img", "/tmp/iso/initramfs.img"]
    last = cmds[-1]
    assert last[0] == "xorriso"
    joined = " ".join(last)
    assert "-o" in last and "/tmp/aios.iso" in last
    assert "AIOS" in last
    assert "EFI/BOOT/BOOTX64.EFI" in joined
    assert "ubuntu" not in " ".join(" ".join(c) for c in cmds).lower()
    with pytest.raises(BootImageError):
        plan_efi_iso(output="/tmp/aios.iso", kernel="/k", initramfs="/i", work_dir="/w", label="")


def _active_powershell(text: str) -> str:
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    lines = []
    for line in text.splitlines():
        cut = line.split("#", 1)[0]
        lines.append(cut)
    return "\n".join(lines)


def test_hyperv_boot_vm() -> None:
    script = render_hyperv_boot_vm(
        name="aios-boot",
        iso_path=r"D:\\aios\\aios.iso",
        vm_path=r"D:\\aios\\vms\\aios-boot",
        memory_bytes=4 * 1024 ** 3,
        cpu_count=4,
    )
    assert "#Requires -Version" in script
    assert "param(" in script
    assert "$Name" in script and "$IsoPath" in script and "$VmPath" in script
    assert "New-VM" in script
    assert "MicrosoftUEFICertificateAuthority" in script
    assert re.search(r"Generation\s*2|-Generation\s+2", script)
    assert "Start-VM" not in _active_powershell(script)
    assert "aios-boot" in script
    with pytest.raises(BootImageError):
        render_hyperv_boot_vm(name="bad name", iso_path="C:\\a.iso", vm_path="C:\\vm")
    with pytest.raises(BootImageError):
        render_hyperv_boot_vm(iso_path="", vm_path="C:\\vm")
    with pytest.raises(BootImageError):
        render_hyperv_boot_vm(iso_path="C:\\a.iso", vm_path="C:\\vm", cpu_count=0)

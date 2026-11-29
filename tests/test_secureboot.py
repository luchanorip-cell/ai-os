import re

import pytest

from aios.secureboot import (
    FORBIDDEN_KEY_DIRS,
    SecureBootError,
    assert_keys_outside_repo,
    plan_create_keys,
    plan_sbsign,
    plan_shim_files,
    render_hyperv_sb_script,
    render_keys_readme,
)


def test_keys_outside_repo() -> None:
    assert "scripts" in FORBIDDEN_KEY_DIRS and ".git" in FORBIDDEN_KEY_DIRS
    assert_keys_outside_repo(keys_dir="/var/lib/aios/sb-keys", repo_root="/src/ai-os")
    with pytest.raises(SecureBootError):
        assert_keys_outside_repo(keys_dir="/src/ai-os/scripts/keys", repo_root="/src/ai-os")
    with pytest.raises(SecureBootError):
        assert_keys_outside_repo(keys_dir="/src/ai-os", repo_root="/src/ai-os")
    with pytest.raises(SecureBootError):
        assert_keys_outside_repo(keys_dir="  ", repo_root="/src/ai-os")


def test_plans() -> None:
    keys = "/var/lib/aios/sb-keys"
    cmds = plan_create_keys(keys_dir=keys)
    flat = " ".join(" ".join(c) for c in cmds)
    assert "openssl" in flat and keys in flat
    assert "git add" not in flat and "/.git/" not in flat
    sign = plan_sbsign(
        efi="/out/BOOTX64.EFI",
        key=keys + "/DB.key",
        cert=keys + "/DB.crt",
        output="/out/BOOTX64.signed.EFI",
    )
    sflat = " ".join(" ".join(c) for c in sign)
    assert "sbsign" in sflat
    assert "--key" in sflat and keys + "/DB.key" in sflat
    assert "--cert" in sflat and keys + "/DB.crt" in sflat
    assert "--output" in sflat and "/out/BOOTX64.signed.EFI" in sflat
    assert "/out/BOOTX64.EFI" in sflat
    shim = plan_shim_files(
        staging_dir="/mnt/esp", signed_efi="/out/BOOTX64.signed.EFI", shim="/opt/shim/shimx64.efi"
    )
    sh = " ".join(" ".join(c) for c in shim)
    assert "/mnt/esp/EFI/BOOT/BOOTX64.EFI" in sh
    assert "/opt/shim/shimx64.efi" in sh
    assert "/out/BOOTX64.signed.EFI" in sh
    assert ".efi" in sh.lower()
    with pytest.raises(SecureBootError):
        plan_sbsign(efi="", key="k", cert="c", output="o")


def _active_powershell(text: str) -> str:
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def test_scripts() -> None:
    script = render_hyperv_sb_script(vm_name="aios-boot", keys_dir="/var/lib/aios/sb-keys")
    assert "aios-boot" in script
    assert "/var/lib/aios/sb-keys" in script
    assert "Set-VMFirmware" in script or "SecureBoot" in script
    assert "Start-VM" not in _active_powershell(script)
    readme = render_keys_readme(keys_dir="/var/lib/aios/sb-keys")
    assert "/var/lib/aios/sb-keys" in readme
    low = readme.lower()
    assert "git" in low
    with pytest.raises(SecureBootError):
        render_hyperv_sb_script(vm_name="aios-boot", keys_dir="")

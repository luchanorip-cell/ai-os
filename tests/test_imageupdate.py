import pytest

from aios.imageupdate import (
    CURRENT_EFI,
    DEPLOY_KEY_PATH,
    ESP_BOOT_DIR,
    NEXT_EFI,
    PREV_EFI,
    GitImageError,
    parse_efibootmgr,
    plan_bootnext,
    plan_build_static_git,
    plan_efi_ab_commit,
    plan_efi_ab_rollback,
    plan_efi_ab_stage,
    plan_initramfs_git,
    run_firmware_update,
    ssh_command,
)


def test_constants_and_git_plans() -> None:
    assert DEPLOY_KEY_PATH == "/aios/etc/ssh/deploy_key"
    assert ESP_BOOT_DIR == "/boot/efi/EFI/BOOT"
    assert (CURRENT_EFI, NEXT_EFI, PREV_EFI) == ("BOOTX64.EFI", "BOOTX64-NEXT.EFI", "BOOTX64-PREV.EFI")
    cmds = plan_build_static_git(src="/src/git", prefix="/opt/git", jobs=2)
    flat = " ".join(" ".join(c) for c in cmds).lower()
    assert "git" in flat or "make" in flat or "configure" in flat
    assert "/opt/git" in " ".join(" ".join(c) for c in cmds)
    inst = plan_initramfs_git(prefix="/opt/git", staging_dir="/tmp/initrd")
    inst_flat = " ".join(" ".join(c) for c in inst)
    assert "/tmp/initrd/usr/bin/git" in inst_flat
    assert DEPLOY_KEY_PATH not in inst_flat
    assert "id_rsa" not in inst_flat and ".pem" not in inst_flat
    ssh = ssh_command()
    assert ssh[0] == "ssh" and "-i" in ssh and ssh[ssh.index("-i") + 1] == DEPLOY_KEY_PATH
    with pytest.raises(GitImageError):
        ssh_command(key_path="  ")


def test_efi_ab_and_bootnext() -> None:
    esp = "/boot/efi/EFI/BOOT"
    stage = plan_efi_ab_stage(esp_dir=esp, new_efi="/tmp/new.EFI")
    flat = [" ".join(c) for c in stage]
    assert any(f"{esp}/BOOTX64.EFI" in f and f"{esp}/BOOTX64-PREV.EFI" in f and f.startswith("cp") for f in flat)
    assert any("/tmp/new.EFI" in f and f"{esp}/BOOTX64-NEXT.EFI" in f and f.startswith("cp") for f in flat)
    commit = " ".join(" ".join(c) for c in plan_efi_ab_commit(esp_dir=esp))
    assert f"{esp}/BOOTX64-NEXT.EFI" in commit and f"{esp}/BOOTX64.EFI" in commit
    rb = " ".join(" ".join(c) for c in plan_efi_ab_rollback(esp_dir=esp))
    assert f"{esp}/BOOTX64-PREV.EFI" in rb and f"{esp}/BOOTX64.EFI" in rb
    bn = plan_bootnext(entry_id="0001")
    assert bn[0][0] == "efibootmgr" or bn[0] == "efibootmgr"
    bn_flat = " ".join(" ".join(c) if isinstance(c, list) else c for c in (bn if isinstance(bn[0], list) else [bn]))
    # plan_bootnext returns list[list[str]]
    bn_flat = " ".join(" ".join(c) for c in (bn if isinstance(bn[0], list) else [bn]))
    assert "0001" in bn_flat and ("-n" in bn_flat or "--bootnext" in bn_flat)
    with pytest.raises(GitImageError):
        plan_bootnext(entry_id="")


def test_parse_efibootmgr() -> None:
    text = "BootCurrent: 0001\nBoot0001* aios\nBoot0002  old-fw\nTimeout: 1 seconds\n"
    rows = parse_efibootmgr(text)
    by_id = {r["id"]: r for r in rows}
    assert by_id["0001"]["name"] == "aios" and by_id["0001"]["current"] is True
    assert by_id["0002"]["name"] == "old-fw" and by_id["0002"]["current"] is False


def test_run_firmware_update() -> None:
    calls = {"n": 0}

    def ok():
        calls["n"] += 1
        return {"ok": True, "status": "ok"}

    def bad():
        calls["n"] += 1
        return {"ok": False, "status": "unhealthy"}

    skip = run_firmware_update(staged=False, healthcheck=ok)
    assert skip["ok"] is False and skip["action"] == "skip" and calls["n"] == 0
    committed = run_firmware_update(staged=True, healthcheck=ok)
    assert committed["ok"] is True and committed["action"] == "commit" and committed["rolled_back"] is False
    calls["n"] = 0
    rolled = run_firmware_update(staged=True, healthcheck=bad)
    assert rolled["action"] == "rollback" and rolled["rolled_back"] is True and rolled["ok"] is False
    assert calls["n"] == 1

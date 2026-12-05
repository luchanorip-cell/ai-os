"""scripts/desktop/deploy/update-installed.sh: обновление только ядра не трогает sysroot."""
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/desktop/deploy/update-installed.sh"


def test_syntax():
    subprocess.run(["sh", "-n", str(SCRIPT)], check=True)


def test_kernel_only_update_skips_sysroot():
    text = SCRIPT.read_text()
    kernel_only = text.index('[ ! -f "$U/system-desktop.tar.zst" ] && [ ! -f "$U/overlay.tar.zst" ]')
    # ветка «только BOOTX64.EFI» проверяется раньше распаковки и замены sysroot
    assert kernel_only < text.index('zstd -dc "$U/overlay.tar.zst"')
    assert kernel_only < text.index('zstd -dc "$U/system-desktop.tar.zst"')
    assert kernel_only < text.index('mv "$S" "/aios/sysroot.prev-$TS"')
    # снапшот — до любых изменений
    assert text.index("/api/snapshot") < kernel_only


def test_migrate_9router_url(tmp_path):
    import yaml
    mig = SCRIPT.parent / "migrate-9router-url.py"
    cfg = tmp_path / "aios.yaml"
    cfg.write_text(yaml.safe_dump({"engine": {"backend": "openai",
                                              "openai": {"profile": "9router", "base_url": "http://r.example/v1"}}}))
    subprocess.run(["python3", str(mig), str(cfg)], check=True)
    assert yaml.safe_load(cfg.read_text())["engine"]["providers"]["9router"]["base_url"] == "http://r.example/v1"
    other = tmp_path / "b.yaml"
    other.write_text(yaml.safe_dump({"engine": {"backend": "builtin"}}))
    subprocess.run(["python3", str(mig), str(other)], check=True)
    assert "providers" not in yaml.safe_load(other.read_text())["engine"]


def test_make_update_disk(tmp_path):
    import shutil
    if not shutil.which("qemu-img"):
        import pytest
        pytest.skip("нет qemu-img")
    efi = tmp_path / "BOOTX64.EFI"
    efi.write_bytes(b"MZ" + b"\0" * 4096)
    out = tmp_path / "u.vhd"
    subprocess.run(["bash", str(SCRIPT.parent / "make-update-disk.sh"), "--efi", str(efi), "--name", "updT",
                    "--out", str(out)], check=True, capture_output=True)
    names = subprocess.run(["tar", "tf", str(out)], check=True, capture_output=True, text=True).stdout.split()
    assert names == ["SHA256SUMS", "go.sh", "update-installed.sh", "migrate-9router-url.py", "BOOTX64.EFI"]
    d = tmp_path / "x"
    d.mkdir()
    subprocess.run(["tar", "xf", str(out), "-C", str(d)], check=True)
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=d, check=True, capture_output=True)
    go = (d / "go.sh").read_text()
    assert go.index("update-installed.sh") < go.index("migrate-9router-url.py")  # конфиг — после снапшота


def test_esp_checked_early_and_restored_ro():
    text = SCRIPT.read_text()
    assert text.index("ESP /boot/efi не смонтирован") < text.index("/api/snapshot")
    assert "trap 'mount -o remount,ro /boot/efi" in text


def test_migrate_keeps_mode(tmp_path):
    import os
    import yaml
    cfg = tmp_path / "aios.yaml"
    cfg.write_text(yaml.safe_dump({"engine": {"openai": {"profile": "9router", "base_url": "http://r.example/v1"}}}))
    os.chmod(cfg, 0o600)
    subprocess.run(["python3", str(SCRIPT.parent / "migrate-9router-url.py"), str(cfg)], check=True)
    assert (os.stat(cfg).st_mode & 0o777) == 0o600

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from aios import iso_build as ib

WORK = Path(__file__).resolve().parents[1] / "scripts" / "iso"
CYR = re.compile("[А-Яа-яЁё]")
SHA = "a" * 64
INPUTS = dict(grub_efi="/in/grub.efi", kernel="/in/vmlinuz", initramfs="/in/initrd", payload_tar="/in/system.tar.zst",
              payload_efi="/in/BOOTX64.EFI", models_dir="/in/models")


def files_for(variant, skip=()):
    out = []
    for p in ib.iso_layout(variant):
        if p in ("aios/manifest.json", "aios/SHA256SUMS") or p in skip:
            continue
        out.append(dict(path=p, size=10, sha256=SHA))
    return out


def test_constants():
    assert ib.ISO_LABEL == "AIOS_INSTALL"
    assert ib.FAT32_FILE_LIMIT == 4 * 1024 ** 3 - 1
    assert ib.MODEL_FILES == {"next": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf", "small": "Qwen3-8B-Q4_K_M.gguf"}


def test_iso_filename():
    assert ib.iso_filename("0.2.0", "lite") == "aios-0.2.0-lite-x86_64.iso"
    assert ib.iso_filename("1.0.0-rc.1", "full") == "aios-1.0.0-rc.1-full-x86_64.iso"
    for v, var in (("1.0", "full"), ("x", "lite"), ("1.0.0", "huge"), ("1.0.0-", "full")):
        with pytest.raises(ib.IsoError):
            ib.iso_filename(v, var)


def test_layout():
    full, lite = ib.iso_layout("full"), ib.iso_layout("lite")
    base = {"EFI/BOOT/BOOTX64.EFI": "bootloader", "boot/grub/grub.cfg": "grub-config", "boot/vmlinuz-aios": "kernel",
            "boot/initramfs-aios": "initramfs", "boot/efiboot.img": "esp-image",
            "aios/payload/system.tar.zst": "payload", "aios/payload/BOOTX64.EFI": "payload-efi",
            "aios/manifest.json": "manifest", "aios/SHA256SUMS": "checksums"}
    for k, v in base.items():
        assert lite[k] == v and full[k] == v
    assert lite["models/Qwen3-8B-Q4_K_M.gguf"] == "model" and full["models/Qwen3-8B-Q4_K_M.gguf"] == "model"
    assert full["models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"] == "model"
    assert "models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" not in lite
    assert not any(p.startswith("/") for p in full)
    with pytest.raises(ib.IsoError):
        ib.iso_layout("x")


def test_boot_entries_and_grub():
    e = ib.boot_entries()
    assert [x["id"] for x in e] == ["install", "install-text", "live"]
    for x in e:
        assert f"aios.mode={x['mode']}" in x["cmdline"] and "quiet" in x["cmdline"].split()
        assert "root=" not in x["cmdline"] and CYR.search(x["title"])
    cfg = ib.render_grub_cfg(e, default_id="install-text", timeout=5)
    assert "set timeout=5" in cfg and "set default=1" in cfg
    assert cfg.count("menuentry ") == 3 and cfg.count("initrd /boot/initramfs-aios") == 3
    assert cfg.count("linux /boot/vmlinuz-aios") == 3 and "aios.mode=live" in cfg
    for kw in (dict(default_id="zzz", timeout=1), dict(default_id="live", timeout=-1), dict(default_id="live", timeout="5")):
        with pytest.raises(ib.IsoError):
            ib.render_grub_cfg(e, **kw)
    with pytest.raises(ib.IsoError):
        ib.render_grub_cfg([], default_id="live", timeout=1)
    bad = [dict(e[0], title='a"b')]
    with pytest.raises(ib.IsoError):
        ib.render_grub_cfg(bad, default_id="install", timeout=1)


def test_manifest_ok_and_models():
    m = ib.build_manifest(variant="lite", version="0.2.0", files=list(reversed(files_for("lite"))))
    assert m["schema"] == 1 and m["variant"] == "lite" and m["models"] == ["Qwen3-8B-Q4_K_M.gguf"]
    assert [f["path"] for f in m["files"]] == sorted(f["path"] for f in m["files"])
    assert ib.validate_manifest(m) == []
    mf = ib.build_manifest(variant="full", version="0.2.0", files=files_for("full"))
    assert mf["models"] == ["Qwen3-8B-Q4_K_M.gguf", "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"]
    assert ib.validate_manifest(mf) == []


def test_manifest_errors():
    good = ib.build_manifest(variant="full", version="0.2.0", files=files_for("full"))
    def errs(mut):
        m = json.loads(json.dumps(good))
        mut(m)
        r = ib.validate_manifest(m)
        assert r and all(isinstance(x, str) and CYR.search(x) for x in r)
    errs(lambda m: m.update(schema=2))
    errs(lambda m: m.update(variant="huge"))
    errs(lambda m: m.update(version="x"))
    errs(lambda m: m.update(files=[]))
    errs(lambda m: m["files"][0].update(sha256="A" * 64))
    errs(lambda m: m["files"][0].update(sha256="abc"))
    errs(lambda m: m["files"][0].update(size=-1))
    errs(lambda m: m["files"][0].update(size=True))
    errs(lambda m: m["files"][0].update(path="../etc/passwd"))
    errs(lambda m: m["files"][0].update(path="/abs"))
    errs(lambda m: m["files"].append(dict(m["files"][0])))
    errs(lambda m: m["files"].pop())
    errs(lambda m: m.update(models=["x"]))
    assert len(ib.validate_manifest("not a dict")) == 1


def test_sha256sums_roundtrip():
    fs = [dict(path="b/x", size=1, sha256="b" * 64), dict(path="a", size=1, sha256=SHA)]
    t = ib.render_sha256sums(fs)
    assert t == f"{SHA}  a\n{'b' * 64}  b/x\n"
    assert ib.parse_sha256sums(t) == {"a": SHA, "b/x": "b" * 64}
    assert ib.parse_sha256sums("\n" + t + "\n") == {"a": SHA, "b/x": "b" * 64}
    for bad in ("zz  a\n", f"{SHA} a\n", f"{SHA}  a\n{SHA}  a\n"):
        with pytest.raises(ib.IsoError):
            ib.parse_sha256sums(bad)


def test_split_fat32():
    lim = ib.FAT32_FILE_LIMIT
    assert ib.plan_split_for_fat32("m.gguf", 100) == [dict(name="m.gguf", size=100, offset=0)]
    assert ib.plan_split_for_fat32("m.gguf", lim) == [dict(name="m.gguf", size=lim, offset=0)]
    size = 48410988384
    parts = ib.plan_split_for_fat32("m.gguf", size)
    assert sum(p["size"] for p in parts) == size and all(p["size"] <= lim for p in parts)
    assert [p["name"] for p in parts][:2] == ["m.gguf.part001", "m.gguf.part002"]
    off = 0
    for i, p in enumerate(parts):
        assert p["offset"] == off
        off += p["size"]
        if i < len(parts) - 1:
            assert p["size"] == lim
    assert len(parts) == -(-size // lim) == 12
    p2 = ib.plan_split_for_fat32("x", 25, limit=10)
    assert [q["size"] for q in p2] == [10, 10, 5]
    for args in (("x", -1), ("", 5)):
        with pytest.raises(ib.IsoError):
            ib.plan_split_for_fat32(*args)
    with pytest.raises(ib.IsoError):
        ib.plan_split_for_fat32("x", 5, limit=0)


def test_xorriso():
    a = ib.plan_xorriso(tree="/w/tree", output="/o/x.iso")
    assert a[:3] == ["xorriso", "-as", "mkisofs"] and a[-1] == "/w/tree"
    s = " ".join(a)
    for frag in ("-iso-level 3", "-V AIOS_INSTALL", "-o /o/x.iso", "-e boot/efiboot.img", "-no-emul-boot", "-isohybrid-gpt-basdat"):
        assert frag in s
    for kw in (dict(label=""), dict(label="a" * 5), dict(label="X" * 33), dict(label="A B"), dict(tree=""), dict(output="")):
        args = dict(tree="/t", output="/o.iso")
        args.update(kw)
        with pytest.raises(ib.IsoError):
            ib.plan_xorriso(**args)


def test_disk_need():
    assert ib.estimate_disk_need(10) == 20 + 1024 ** 3
    with pytest.raises(ib.IsoError):
        ib.estimate_disk_need(0)


def plan(variant):
    return ib.plan_build(variant=variant, version="0.2.0", workdir="/w", output_dir="/out", inputs=INPUTS)


def test_plan_build_lite_vs_full():
    lite, full = plan("lite"), plan("full")
    for steps in (lite, full):
        assert steps and all(isinstance(s, list) and s and all(isinstance(x, str) for x in s) for s in steps)
        text = "\n".join(" ".join(s) for s in steps)
        assert "/dev/" not in text and "sudo" not in text
        assert steps[0][:2] == ["mkdir", "-p"]
        assert "mkfs.vfat" in text and "efiboot.img" in text
        assert steps[-1][0] == "sha256sum" and steps[-1][-1].endswith(".iso")
        assert any(s[:2] == ["python3", "-m"] and "write-manifest" in s for s in steps)
        assert any(s[:2] == ["python3", "-m"] and "write-grub-cfg" in s for s in steps)
        x = next(i for i, s in enumerate(steps) if s[0] == "xorriso")
        m = next(i for i, s in enumerate(steps) if "write-manifest" in s)
        e = next(i for i, s in enumerate(steps) if "mkfs.vfat" in s)
        assert m < x and e < x and x < len(steps) - 1
    lt = "\n".join(" ".join(s) for s in lite)
    ft = "\n".join(" ".join(s) for s in full)
    assert "Qwen3-8B-Q4_K_M.gguf" in lt and "Qwen3-Next" not in lt
    assert "Qwen3-8B-Q4_K_M.gguf" in ft and "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" in ft
    assert "aios-0.2.0-lite-x86_64.iso" in lt and "aios-0.2.0-full-x86_64.iso" in ft
    assert "/in/grub.efi" in lt and "/in/system.tar.zst" in lt


def test_plan_build_errors():
    with pytest.raises(ib.IsoError):
        ib.plan_build(variant="lite", version="0.2.0", workdir="/w", output_dir="/o", inputs={k: v for k, v in INPUTS.items() if k != "kernel"})
    with pytest.raises(ib.IsoError):
        ib.plan_build(variant="x", version="0.2.0", workdir="/w", output_dir="/o", inputs=INPUTS)


def test_main_write_manifest(tmp_path, capsys):
    tree = tmp_path / "t"
    for p in ib.iso_layout("lite"):
        if p in ("aios/manifest.json", "aios/SHA256SUMS"):
            continue
        f = tree / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(p.encode())
    rc = ib.main(["write-manifest", "--tree", str(tree), "--variant", "lite", "--version", "0.2.0"])
    assert rc == 0
    m = json.loads((tree / "aios/manifest.json").read_text(encoding="utf-8"))
    assert ib.validate_manifest(m) == []
    sums = ib.parse_sha256sums((tree / "aios/SHA256SUMS").read_text())
    assert sums["boot/vmlinuz-aios"] == __import__("hashlib").sha256(b"boot/vmlinuz-aios").hexdigest()
    assert "aios/manifest.json" not in sums
    # неполное дерево -> код 2, файлы не пишутся
    tree2 = tmp_path / "t2"
    (tree2 / "boot").mkdir(parents=True)
    (tree2 / "boot/vmlinuz-aios").write_bytes(b"x")
    assert ib.main(["write-manifest", "--tree", str(tree2), "--variant", "lite", "--version", "0.2.0"]) == 2
    assert not (tree2 / "aios/manifest.json").exists()
    assert ib.main(["bogus"]) == 2


def test_main_plan_and_dry_run(tmp_path, capsys):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(INPUTS))
    args = ["--variant", "lite", "--version", "0.2.0", "--workdir", "/w", "--output-dir", "/o", "--inputs-json", str(inp)]
    assert ib.main(["plan", *args]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == len(ib.plan_build(variant="lite", version="0.2.0", workdir="/w", output_dir="/o", inputs=INPUTS))
    assert ib.main(["run", *args, "--dry-run"]) == 0


def test_build_script():
    sh = WORK / "build-iso.sh"
    text = sh.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text
    assert "aios.iso_build" in text and "of=/dev" not in text
    bash = shutil.which("bash")
    if bash:
        assert subprocess.run([bash, "-n", str(sh)]).returncode == 0


def test_main_write_grub_cfg(tmp_path):
    assert ib.main(["write-grub-cfg", "--tree", str(tmp_path)]) == 0
    cfg = (tmp_path / "boot/grub/grub.cfg").read_text(encoding="utf-8")
    assert "set timeout=5" in cfg and "set default=0" in cfg and cfg.count("menuentry ") == 3
    assert ib.main(["write-grub-cfg", "--tree", str(tmp_path), "--default", "live", "--timeout", "0"]) == 0
    assert "set default=2" in (tmp_path / "boot/grub/grub.cfg").read_text(encoding="utf-8")
    assert ib.main(["write-grub-cfg", "--tree", str(tmp_path), "--default", "zzz"]) == 2

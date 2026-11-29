import hashlib
import math

import pytest

from aios.provision import (
    BACKUP_MODEL_ID,
    DEFAULT_QUANT,
    HF_REPO,
    MODELS_MOUNT,
    MODELS_SUBVOL,
    OFFICIAL_GGUF_BYTES,
    ProvisionError,
    check_space,
    gguf_filename,
    hf_url,
    parse_install_command,
    plan_download,
    plan_full_image,
    plan_import,
    plan_models_subvol,
    recommend_install,
    sha256_hex,
    verify_sha256,
)

GiB = 1024 ** 3


def test_constants_and_names() -> None:
    assert MODELS_SUBVOL == "@models" and MODELS_MOUNT == "/models"
    assert HF_REPO == "Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF"
    assert DEFAULT_QUANT == "Q4_K_M" and BACKUP_MODEL_ID == "Qwen3-0.6B-Q8_0"
    assert OFFICIAL_GGUF_BYTES["Q4_K_M"] == 48410988384
    assert gguf_filename("Q4_K_M") == "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"
    assert hf_url("Q8_0").endswith("/Qwen3-Next-80B-A3B-Instruct-Q8_0.gguf")
    assert HF_REPO in hf_url("Q8_0")
    with pytest.raises(ProvisionError):
        gguf_filename("F16")
    with pytest.raises(ProvisionError):
        gguf_filename("Q3_K")


def test_recommend_and_space() -> None:
    tight = recommend_install(ram_bytes=16 * GiB, disk_free_bytes=10 * GiB)
    assert tight["mode"] == "backup" and tight["quant"] == BACKUP_MODEL_ID
    assert tight["reason"].strip()
    low_ram = recommend_install(ram_bytes=3 * GiB, disk_free_bytes=200 * GiB)
    assert low_ram["mode"] == "full" and low_ram["quant"] == "Q4_K_M"
    roomy = recommend_install(ram_bytes=32 * GiB, disk_free_bytes=200 * GiB)
    assert roomy["mode"] == "full" and roomy["quant"] == "Q8_0"
    assert roomy["bytes"] == OFFICIAL_GGUF_BYTES["Q8_0"]
    ok = check_space(need_bytes=100, free_bytes=100)
    assert ok["ok"] is True
    short = check_space(need_bytes=200, free_bytes=100)
    assert short["ok"] is False and short["reason"].strip()
    with pytest.raises(ProvisionError):
        check_space(need_bytes=-1, free_bytes=1)


def test_sha256() -> None:
    data = b"hello-aios"
    digest = sha256_hex(data)
    assert digest == hashlib.sha256(data).hexdigest()
    assert len(digest) == 64
    assert verify_sha256(digest, digest.upper()) is True
    other = sha256_hex(b"other")
    assert verify_sha256(digest, other) is False
    with pytest.raises(ProvisionError):
        verify_sha256("abc", digest)


def test_plans_and_command() -> None:
    cmds = plan_download(dest_dir="/models", quant="Q4_K_M", resume=True)
    flat = " ".join(" ".join(c) for c in cmds)
    assert "curl" in flat or "wget" in flat
    assert hf_url("Q4_K_M") in flat
    assert "/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" in flat
    assert "-C -" in flat or "--continue" in flat or " -c " in (" " + flat + " ")
    imp = plan_import(source="/mnt/share/model.gguf", dest_dir="/models")
    assert any(c[0] in {"cp", "rsync"} for c in imp)
    assert "/mnt/share/model.gguf" in " ".join(" ".join(c) for c in imp)
    sub = plan_models_subvol(top="/aios-top")
    assert sub[0] == ["btrfs", "subvolume", "create", "/aios-top/@models"]
    assert sub[1] == ["mkdir", "-p", "/models"]
    mount = " ".join(sub[2])
    assert "subvol=@models" in mount and "/models" in mount
    assert parse_install_command("/model install") == {"action": "install", "quant": "Q4_K_M", "source": None}
    assert parse_install_command("/модель установить Q8_0") == {
        "action": "install",
        "quant": "Q8_0",
        "source": None,
    }
    got = parse_install_command("/model install --from /mnt/share/model.gguf")
    assert got["action"] == "install" and got["source"] == "/mnt/share/model.gguf" and got["quant"] is None
    with pytest.raises(ProvisionError):
        parse_install_command("привет")


def test_full_image() -> None:
    skip = plan_full_image(include_weights=False, quant="Q4_K_M", size_gb=8)
    assert skip["include_weights"] is False and skip["min_size_gb"] == 8
    need = math.ceil((OFFICIAL_GGUF_BYTES["Q4_K_M"] + 2 * GiB) / GiB)
    full = plan_full_image(include_weights=True, quant="Q4_K_M", size_gb=need)
    assert full["min_size_gb"] == need
    assert "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" in " ".join(" ".join(c) for c in full["steps"])
    with pytest.raises(ProvisionError):
        plan_full_image(include_weights=True, quant="Q4_K_M", size_gb=8)
    with pytest.raises(ProvisionError):
        plan_full_image(include_weights=True, quant="F16", size_gb=200)

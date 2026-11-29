"""Проверки сборочных файлов загрузочного образа (scripts/build-image)."""
from __future__ import annotations

import importlib.util
import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BI = ROOT / "scripts" / "build-image"


def _boot_image():
    path = ROOT / "aios" / "boot_image.py"
    spec = importlib.util.spec_from_file_location("boot_image", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fragment_has_required_kconfig():
    bi = _boot_image()
    text = (BI / "kernel.fragment").read_text(encoding="utf-8")
    assert bi.validate_kernel_fragment(text) == []


def test_fragment_has_hyperv_gen2_drivers():
    text = (BI / "kernel.fragment").read_text(encoding="utf-8")
    for opt in ("CONFIG_HYPERV_KEYBOARD=y", "CONFIG_HID_HYPERV_MOUSE=y", "CONFIG_DRM_HYPERV=y",
                "CONFIG_SERIAL_8250_CONSOLE=y", "CONFIG_DEVTMPFS=y", "CONFIG_BLK_DEV_INITRD=y"):
        assert opt in text


def test_rootfs_python_compiles():
    for name in ("aiosd.py", "aios-chat.py"):
        py_compile.compile(str(BI / "rootfs" / "usr" / "lib" / "aios" / name), doraise=True)


def test_init_starts_daemon_and_no_inference_in_kernel():
    init = (BI / "rootfs" / "init").read_text(encoding="utf-8")
    assert init.startswith("#!/bin/sh")
    assert "/usr/lib/aios/aiosd.py" in init
    assert ("LABEL=aios-data" in init or "findfs LABEL=aios-data" in init
            or "find_label aios-data" in init)
    assert "ring 0" in init


def test_default_config_is_valid():
    from aios.config import load_config
    cfg = load_config(BI / "rootfs" / "etc" / "aios" / "aios.yaml")
    # v2: по умолчанию встроенная модель, внешний API остаётся настроенным переключателем
    assert cfg["engine"]["backend"] == "builtin"
    assert cfg["engine"]["builtin"]["models_dir"] == "/models"
    assert cfg["engine"]["openai"]["api_key_env"] == "AIOS_API_KEY"
    assert "api_key" not in cfg["engine"]["openai"]
    assert cfg["update"]["mode"] == "notify"


def test_v2_rootfs_files_present():
    for rel in ("usr/lib/aios/webchat.html", "usr/lib/aios/gui-session.sh", "usr/lib/aios/foot.ini"):
        assert (BI / "rootfs" / rel).is_file(), rel
    for rel in ("alpine-env.sh", "build-llama.sh", "sign-efi.sh"):
        assert (BI / rel).is_file(), rel


def test_llama_build_has_no_avx512():
    text = (BI / "build-llama.sh").read_text()
    assert "GGML_AVX512=OFF" in text and "GGML_AVX2=ON" in text


def test_kernel_fragment_frees_drm_for_wayland():
    frag = (BI / "kernel.fragment").read_text()
    assert "# CONFIG_FB_HYPERV is not set" in frag
    assert "CONFIG_EFIVAR_FS=y" in frag


def test_sign_script_keeps_keys_outside_repo():
    text = (BI / "sign-efi.sh").read_text()
    assert "assert_keys_outside_repo" in text and "sbverify" in text


def test_aiosd_v2_compiles_and_has_tools():
    import py_compile
    src = BI / "rootfs" / "usr" / "lib" / "aios" / "aiosd.py"
    py_compile.compile(str(src), doraise=True)
    text = src.read_text()
    for needle in ("--jinja", "/model install", "webchat.token", "--initdb"):
        assert needle in text, needle

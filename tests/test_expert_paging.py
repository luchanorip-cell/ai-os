"""CG-NSREP v5: патч llama.cpp в сборке и флаги подкачки MoE-экспертов в движке."""
import re
import struct
from pathlib import Path

from aios.embedded import (
    EXPERT_PAGING_MAX_MIB,
    expert_paging_args,
    expert_paging_mib,
    gguf_expert_count,
    model_is_moe,
)

ROOT = Path(__file__).resolve().parents[1]
BI = ROOT / "scripts" / "build-image"
GiB = 1024 ** 3


def _gguf(path: Path, kv: list[tuple[str, int, bytes]]) -> Path:
    def s(x: str) -> bytes:
        b = x.encode()
        return struct.pack("<Q", len(b)) + b

    body = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv))
    for key, vtype, raw in kv:
        body += s(key) + struct.pack("<I", vtype) + raw
    path.write_bytes(body)
    return path


def _str(x: str) -> bytes:
    return struct.pack("<Q", len(x.encode())) + x.encode()


def test_gguf_expert_count_moe_and_dense(tmp_path):
    tokens = struct.pack("<IQ", 8, 3) + _str("a") + _str("bb") + _str("ccc")
    moe = _gguf(tmp_path / "m.gguf", [
        ("general.architecture", 8, _str("qwen3next")),
        ("tokenizer.ggml.tokens", 9, tokens),
        ("qwen3next.block_count", 4, struct.pack("<I", 48)),
        ("qwen3next.expert_count", 4, struct.pack("<I", 512)),
    ])
    dense = _gguf(tmp_path / "d.gguf", [
        ("general.architecture", 8, _str("qwen3")),
        ("qwen3.block_count", 4, struct.pack("<I", 28)),
        ("tokenizer.ggml.scores", 9, struct.pack("<IQ", 6, 2) + struct.pack("<ff", 0.1, 0.2)),
    ])
    assert gguf_expert_count(str(moe)) == 512 and model_is_moe(str(moe))
    assert gguf_expert_count(str(dense)) == 0 and not model_is_moe(str(dense))
    # имя «A3B» не важно, если метаданные прочитаны
    named = dense.rename(tmp_path / "Fake-30B-A3B.gguf")
    assert not model_is_moe(str(named))


def test_moe_by_name_when_no_metadata(tmp_path):
    assert gguf_expert_count(str(tmp_path / "none.gguf")) is None
    assert model_is_moe("/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf")
    assert model_is_moe("/models/granite-3.0-1b-a400m-instruct-Q4_K_M.gguf")
    assert model_is_moe("/models/Mixtral-8x7B-v0.1.Q4_K_M.gguf")
    assert not model_is_moe("/models/Qwen3-1.7B-Q4_K_M.gguf")
    assert not model_is_moe("/models/Qwen3-8B-Q4_K_M.gguf")


def test_paging_budget_from_ram():
    # 20 ГБ (замер на ПК) -> ровно 6144; больше — не выше 6144
    assert expert_paging_mib(ram_total_bytes=20 * GiB, ram_available_bytes=18 * GiB) == 6144
    assert expert_paging_mib(ram_total_bytes=64 * GiB) == EXPERT_PAGING_MAX_MIB
    # мало RAM — меньше, кратно 256; мало свободной — ещё меньше
    assert expert_paging_mib(ram_total_bytes=4 * GiB, ram_available_bytes=3 * GiB) == 1024
    assert expert_paging_mib(ram_total_bytes=16 * GiB, ram_available_bytes=2 * GiB) == 1024
    assert expert_paging_mib(ram_total_bytes=512 * 1024 ** 2) == 0
    for ram in (3, 5, 7, 12, 24):
        assert expert_paging_mib(ram_total_bytes=ram * GiB) % 256 == 0


def test_paging_args_only_for_moe():
    assert expert_paging_args(is_moe=False, ram_total_bytes=32 * GiB) == []
    assert expert_paging_args(is_moe=True, ram_total_bytes=20 * GiB) == [
        "--expert-prefetch", "off", "--expert-paging-mib", "6144"]
    # заданное вручную в engine.builtin.extra_args не перебиваем
    assert expert_paging_args(is_moe=True, ram_total_bytes=20 * GiB, user_args=["--expert-paging-mib", "0"]) == []
    assert expert_paging_args(is_moe=True, ram_total_bytes=20 * GiB, user_args=["--expert-prefetch=multisig"]) == []
    assert expert_paging_args(is_moe=True, ram_total_bytes=256 * 1024 ** 2) == []


def test_build_pins_llama_and_applies_patch():
    text = (BI / "build-llama.sh").read_text()
    assert re.search(r'LLAMA_REF="115deee[0-9a-f]{33}"', text)
    assert "patches/llama.cpp" in text and "git -C" in text and " apply " in text
    assert "--expert-paging-mib" in text  # проверка, что патч реально попал в бинарник
    assert "--branch master" not in text
    allb = (BI / "build-all.sh").read_text()
    assert '"$HERE/build-llama.sh" --alpine "$WORK/alpine"' in allb
    assert "[[ -x \"$WORK/alpine/opt/llama/bin/llama-server\" ]] ||" not in allb


def test_patch_file_present_and_clean():
    patches = sorted((ROOT / "patches" / "llama.cpp").glob("*.patch"))
    assert [p.name for p in patches] == ["0001-cg-nsrep-v5-expert-paging.patch", "0002-lazy-kv-zero.patch",
                                           "0003-fa-tiled-quant-kv.patch"]
    text = patches[0].read_text()
    for flag in ("--expert-paging-mib", "--expert-prefetch", "llama-expert-paging.cpp"):
        assert flag in text
    # 0002: обнуление KV через madvise(MADV_DONTNEED) — память под 256K-контекст занимается по мере заполнения
    lazy = patches[1].read_text()
    assert "MADV_DONTNEED" in lazy and "GGML_CPU_EAGER_CLEAR" in lazy and "ggml_backend_cpu_buffer_clear_owned" in lazy
    # 0003: квантованный KV в тайловом GEMM-пути flash attention на CPU (префилл с KV q4_0/q8_0 не в 4 раза медленнее)
    fa = patches[2].read_text()
    assert "kv_to_float" in fa and "GGML_FA_QUANT_SCALAR" in fa


def test_aiosd_adds_paging_only_for_moe():
    src = (BI / "rootfs" / "usr" / "lib" / "aios" / "aiosd.py").read_text()
    assert "embedded.model_is_moe(path)" in src
    assert 'engine_supports(' in src and '"--expert-paging-mib"' in src
    assert 'b.get("expert_paging", True)' in src


def _daemon(tmp_path, monkeypatch, ram_gib: int):
    import importlib.util
    import sys

    lib = BI / "rootfs" / "usr" / "lib" / "aios"
    sys.path.insert(0, str(lib))
    spec = importlib.util.spec_from_file_location("aiosd_paging_test", lib / "aiosd.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "RUN", str(tmp_path))
    monkeypatch.setattr(m, "meminfo", lambda: {"MemTotal": ram_gib * GiB, "MemAvailable": (ram_gib - 1) * GiB})
    d = m.Daemon()
    models = tmp_path / "models"
    models.mkdir()
    d.cfg.setdefault("engine", {})["builtin"] = {"models_dir": str(models), "binary": "/x/llama-server"}
    d.engine_supports = lambda binary, flag: True
    return d, models


def test_engine_plan_moe_vs_dense(tmp_path, monkeypatch):
    d, models = _daemon(tmp_path, monkeypatch, 20)
    _gguf(models / "Qwen3-1.7B-Q4_K_M.gguf", [("qwen3.block_count", 4, struct.pack("<I", 28))])
    argv = d.engine_plan()["argv"]
    assert not any(a.startswith("--expert") for a in argv)

    d.cfg["engine"]["builtin"]["model_file"] = "moe.gguf"
    _gguf(models / "moe.gguf", [("qwen3next.expert_count", 4, struct.pack("<I", 512))])
    plan = d.engine_plan()
    i = plan["argv"].index("--expert-paging-mib")
    assert plan["argv"][i + 1] == "6144" and plan["argv"][plan["argv"].index("--expert-prefetch") + 1] == "off"
    assert "CG-NSREP" in plan["reason"]

    d.cfg["engine"]["builtin"]["expert_paging"] = False
    assert "--expert-paging-mib" not in d.engine_plan()["argv"]


def test_engine_plan_skips_unpatched_binary(tmp_path, monkeypatch):
    d, models = _daemon(tmp_path, monkeypatch, 4)
    _gguf(models / "moe.gguf", [("granitemoe.expert_count", 4, struct.pack("<I", 32))])
    plan = d.engine_plan()
    assert plan["argv"][plan["argv"].index("--expert-paging-mib") + 1] == "1024"
    d.engine_supports = lambda binary, flag: False
    assert "--expert-paging-mib" not in d.engine_plan()["argv"]

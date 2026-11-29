import copy
import re

import pytest

from aios import model_catalog as mc

GIB = 1024 ** 3
CYR = re.compile("[А-Яа-яЁё]")


def prof(**kw):
    base = dict(ram_bytes=64 * GIB, vram_bytes=0, cpu_threads=16, avx2=True, avx512=False,
                disk_free_bytes=500 * GIB)
    base.update(kw)
    return base


def test_catalog_constants():
    assert set(mc.MODELS) == {mc.NEXT_ID, mc.SMALL_ID}
    n, s = mc.MODELS[mc.NEXT_ID], mc.MODELS[mc.SMALL_ID]
    assert n["bytes"] == 48410988384 and n["quant"] == "Q4_K_M" and n["kind"] == "moe"
    assert n["sha256"] == "d103b2733ec1012a52d01edda66b7e5c24ae50508c9f99f5297ea459ef3c061a"
    assert n["filename"] == "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"
    assert s["bytes"] == 5027783488 and s["kind"] == "dense"
    assert s["sha256"] == "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785"
    assert s["repo"] == "Qwen/Qwen3-8B-GGUF" and s["filename"] == "Qwen3-8B-Q4_K_M.gguf"
    for m in mc.MODELS.values():
        for k in ("id", "title", "repo", "filename", "quant", "bytes", "sha256", "kind", "license"):
            assert m[k]
        assert m["license"] == "Apache-2.0"
        assert re.fullmatch("[0-9a-f]{64}", m["sha256"])


def test_policy_values():
    p = mc.MODELS_POLICY
    assert p["next_min_ram_bytes"] == 32 * GIB
    assert p["next_min_ram_with_gpu_bytes"] == 16 * GIB
    assert p["next_min_vram_bytes"] == 12 * GIB
    assert p["next_min_threads"] == 8
    assert p["next_min_free_bytes"] == 48410988384 + 16 * GIB
    assert p["small_min_ram_bytes"] == 6 * GIB
    assert p["small_min_free_bytes"] == 5027783488 + 8 * GIB


def test_hf_url():
    assert mc.hf_url(mc.SMALL_ID) == "https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf"
    assert mc.hf_url(mc.NEXT_ID).endswith("/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf")
    with pytest.raises(mc.CatalogError):
        mc.hf_url("nope")


@pytest.mark.parametrize("bad", [
    {"ram_bytes": -1}, {"vram_bytes": True}, {"cpu_threads": 1.5}, {"avx2": 1}, {"avx512": "yes"},
    {"disk_free_bytes": -5},
])
def test_validate_profile_rejects(bad):
    with pytest.raises(mc.CatalogError):
        mc.validate_profile(prof(**bad))


def test_validate_profile_missing_and_copy():
    p = prof()
    del p["avx2"]
    with pytest.raises(mc.CatalogError):
        mc.validate_profile(p)
    q = prof()
    r = mc.validate_profile(q)
    assert r == q and r is not q


def test_strong_machine_gets_next():
    r = mc.select_default_model(prof())
    assert r["model_id"] == mc.NEXT_ID and r["source"] == "auto"
    assert r["reasons"] and all(CYR.search(x) for x in r["reasons"])


def test_threshold_boundaries_next():
    ok = prof(ram_bytes=32 * GIB, cpu_threads=8, disk_free_bytes=48410988384 + 16 * GIB)
    assert mc.select_default_model(ok)["model_id"] == mc.NEXT_ID
    assert mc.select_default_model(prof(ram_bytes=32 * GIB - 1))["model_id"] == mc.SMALL_ID
    assert mc.select_default_model(prof(cpu_threads=7))["model_id"] == mc.SMALL_ID
    assert mc.select_default_model(prof(disk_free_bytes=48410988384 + 16 * GIB - 1))["model_id"] == mc.SMALL_ID


def test_gpu_lowers_ram_requirement():
    p = prof(ram_bytes=16 * GIB, vram_bytes=12 * GIB)
    assert mc.select_default_model(p)["model_id"] == mc.NEXT_ID
    assert mc.select_default_model(prof(ram_bytes=16 * GIB, vram_bytes=12 * GIB - 1))["model_id"] == mc.SMALL_ID
    assert mc.select_default_model(prof(ram_bytes=16 * GIB - 1, vram_bytes=24 * GIB))["model_id"] == mc.SMALL_ID


def test_avx_requirement_for_next():
    assert mc.select_default_model(prof(avx2=False, avx512=True))["model_id"] == mc.NEXT_ID
    r = mc.select_default_model(prof(avx2=False, avx512=False))
    assert r["model_id"] == mc.SMALL_ID and r["warnings"] and all(CYR.search(x) for x in r["warnings"])


def test_small_and_none():
    weak = prof(ram_bytes=8 * GIB, cpu_threads=4, disk_free_bytes=100 * GIB)
    assert mc.select_default_model(weak)["model_id"] == mc.SMALL_ID
    assert mc.select_default_model(prof(ram_bytes=6 * GIB, cpu_threads=2))["model_id"] == mc.SMALL_ID
    r = mc.select_default_model(prof(ram_bytes=6 * GIB - 1, cpu_threads=2))
    assert r["model_id"] is None and "API" in " ".join(r["reasons"])
    r = mc.select_default_model(prof(ram_bytes=8 * GIB, disk_free_bytes=5027783488 + 8 * GIB - 1))
    assert r["model_id"] is None


def test_override():
    weak = prof(ram_bytes=8 * GIB, cpu_threads=4)
    r = mc.select_default_model(weak, override=mc.NEXT_ID)
    assert r["model_id"] == mc.NEXT_ID and r["source"] == "override" and r["warnings"]
    assert all(CYR.search(x) for x in r["warnings"])
    r = mc.select_default_model(prof(), override=mc.SMALL_ID)
    assert r["model_id"] == mc.SMALL_ID and r["source"] == "override"
    r = mc.select_default_model(prof(), override="custom")
    assert r["model_id"] is None and r["source"] == "override"
    with pytest.raises(mc.CatalogError):
        mc.select_default_model(prof(), override="gpt")
    with pytest.raises(mc.CatalogError):
        mc.select_default_model(prof(disk_free_bytes=48410988384 - 1), override=mc.NEXT_ID)


def test_select_is_pure():
    p = prof()
    snap = copy.deepcopy(p)
    mc.select_default_model(p)
    assert p == snap


def test_iso_variants():
    full = mc.plan_iso_variant("full", base_bytes=GIB)
    assert full["include"] == [mc.NEXT_ID, mc.SMALL_ID] and full["post_install_download"] == []
    assert full["total_bytes"] == GIB + 48410988384 + 5027783488
    assert full["needs_iso_level3"] is True
    lite = mc.plan_iso_variant("lite", base_bytes=GIB)
    assert lite["include"] == [mc.SMALL_ID] and lite["post_install_download"] == [mc.NEXT_ID]
    assert lite["total_bytes"] == GIB + 5027783488
    assert lite["needs_iso_level3"] is True
    for bad in (("x", GIB), ("full", 0), ("lite", -1)):
        with pytest.raises(mc.CatalogError):
            mc.plan_iso_variant(bad[0], base_bytes=bad[1])


def test_plan_model_install():
    r = mc.plan_model_install(selected=mc.NEXT_ID, variant="full", free_bytes=100 * GIB)
    assert r["action"] == "copy" and r["ok"] and r["bytes"] == 48410988384
    r = mc.plan_model_install(selected=mc.NEXT_ID, variant="lite", free_bytes=100 * GIB)
    assert r["action"] == "download" and r["url"] == mc.hf_url(mc.NEXT_ID)
    r = mc.plan_model_install(selected=mc.SMALL_ID, variant="lite", free_bytes=100 * GIB)
    assert r["action"] == "copy"
    r = mc.plan_model_install(selected=mc.NEXT_ID, variant="full", free_bytes=10 * GIB)
    assert r["ok"] is False and CYR.search(r["reason"])
    r = mc.plan_model_install(selected=None, variant="lite", free_bytes=0)
    assert r["action"] == "none" and r["model_id"] is None and r["bytes"] == 0 and r["ok"]
    assert r["reason"]
    with pytest.raises(mc.CatalogError):
        mc.plan_model_install(selected="x", variant="full", free_bytes=1)
    with pytest.raises(mc.CatalogError):
        mc.plan_model_install(selected=mc.SMALL_ID, variant="y", free_bytes=1)

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from aios import perf_llm as pl

WORK = Path(__file__).resolve().parents[1] / "scripts"
CYR = re.compile("[А-Яа-яЁё]")
GIB = 1024 ** 3
NB = 48410988384
SB = 5027783488


def test_constants():
    assert pl.GIB == GIB and pl.MLOCK_MARGIN == 0.10 and pl.MIN_CTX == 2048
    assert pl.GPU_RESERVE_BYTES == 3 * GIB and pl.MIN_GPU_BYTES == 4 * GIB
    assert pl.MODEL_NEXT == {"id": "qwen3-next-80b-a3b", "kind": "moe", "bytes": NB, "layers": 48}
    assert pl.MODEL_SMALL == {"id": "qwen3-8b", "kind": "dense", "bytes": SB, "layers": 36}


def test_plan_memory():
    r = pl.plan_memory(ram_bytes=64 * GIB, model_bytes=NB, kv_bytes=4 * GIB)
    assert r["mlock"] is True and r["headroom_bytes"] == 64 * GIB - 2 * GIB - 4 * GIB - NB
    assert r["memlock_limit_bytes"] == NB + 4 * GIB + GIB and r["thp"] == "madvise" and CYR.search(r["reason"])
    r2 = pl.plan_memory(ram_bytes=48 * GIB, model_bytes=NB, kv_bytes=4 * GIB)
    assert r2["mlock"] is False and r2["memlock_limit_bytes"] is None and r2["headroom_bytes"] < 0
    assert r["reason"] != r2["reason"] and CYR.search(r2["reason"])


def test_plan_memory_boundary():
    need = 2 * GIB + GIB + NB + int(NB * 0.10)
    assert pl.plan_memory(ram_bytes=need, model_bytes=NB, kv_bytes=GIB)["mlock"] is True
    assert pl.plan_memory(ram_bytes=need - 1, model_bytes=NB, kv_bytes=GIB)["mlock"] is False
    assert pl.plan_memory(ram_bytes=need, model_bytes=NB, kv_bytes=GIB, os_reserve_bytes=3 * GIB)["mlock"] is False


@pytest.mark.parametrize("kw", [dict(ram_bytes=-1), dict(model_bytes=0), dict(kv_bytes=-1), dict(os_reserve_bytes=-1)])
def test_plan_memory_bad(kw):
    args = dict(ram_bytes=GIB, model_bytes=GIB, kv_bytes=0)
    args.update(kw)
    with pytest.raises(pl.PerfError):
        pl.plan_memory(**args)


def test_render_limits():
    assert pl.render_limits(None) == ""
    assert pl.render_limits(2048) == "aiosd soft memlock 2\naiosd hard memlock 2\n"
    assert pl.render_limits(2049, user="llama") == "llama soft memlock 3\nllama hard memlock 3\n"
    big = NB + 5 * GIB
    kib = -(-big // 1024)
    assert pl.render_limits(big).splitlines()[1] == f"aiosd hard memlock {kib}"
    for kw in (dict(memlock_bytes=0), dict(memlock_bytes=1024, user="Root"), dict(memlock_bytes=1024, user="a b"), dict(memlock_bytes=1024, user="")):
        with pytest.raises(pl.PerfError):
            pl.render_limits(**kw)


def test_plan_thp():
    assert pl.plan_thp() == {"writes": [{"path": "/sys/kernel/mm/transparent_hugepage/enabled", "value": "madvise"},
                                        {"path": "/sys/kernel/mm/transparent_hugepage/defrag", "value": "defer+madvise"}]}


@pytest.mark.parametrize("dev,typ,kind,ra,sched", [
    ("nvme0n1", "nvme", "moe", 128, "none"), ("nvme0n1", "nvme", "dense", 1024, "none"),
    ("sda", "ssd", "moe", 128, "mq-deadline"), ("sda", "ssd", "dense", 1024, "mq-deadline"),
    ("sdb", "hdd", "moe", 512, "mq-deadline"), ("sdb", "hdd", "dense", 2048, "mq-deadline"),
    ("vda", "virtio", "moe", 128, "none"), ("vda", "virtio", "dense", 1024, "none"),
])
def test_plan_io(dev, typ, kind, ra, sched):
    r = pl.plan_io(device=dev, device_type=typ, model_kind=kind)
    assert r["read_ahead_kb"] == ra and r["scheduler"] == sched
    assert r["writes"] == [{"path": f"/sys/block/{dev}/queue/scheduler", "value": sched},
                           {"path": f"/sys/block/{dev}/queue/read_ahead_kb", "value": str(ra)}]


@pytest.mark.parametrize("kw", [dict(device="/dev/sda"), dict(device="sda1"), dict(device="../sda"), dict(device_type="floppy"), dict(model_kind="x"), dict(device="")])
def test_plan_io_bad(kw):
    args = dict(device="sda", device_type="ssd", model_kind="moe")
    args.update(kw)
    with pytest.raises(pl.PerfError):
        pl.plan_io(**args)


def tune(**o):
    a = dict(ram_bytes=64 * GIB, vram_bytes=0, physical_cores=8, logical_threads=16, model=pl.MODEL_NEXT, requested_ctx=32768,
             kv_bytes_per_token=100_000)
    a.update(o)
    return pl.tune_llama(**a)


def test_tune_next_cpu_only():
    r = tune()
    assert r["threads"] == 8 and r["threads_batch"] == 16 and r["ctx"] == 32768
    assert r["n_gpu_layers"] == 0 and r["n_cpu_moe"] is None and r["mlock"] is True and r["warnings"] == []
    assert r["argv"] == ["-t", "8", "-tb", "16", "-c", "32768", "-ngl", "0", "--mlock"]


def test_tune_next_gpu():
    r = tune(vram_bytes=24 * GIB)
    layer = NB // 48
    on_gpu = min(48, (24 * GIB - 3 * GIB) // layer)
    assert on_gpu == 22
    assert r["n_gpu_layers"] == 999 and r["n_cpu_moe"] == 48 - 22
    assert r["argv"][:8] == ["-t", "8", "-tb", "16", "-c", "32768", "-ngl", "999"] and r["argv"][8:10] == ["--n-cpu-moe", "26"]
    big = tune(vram_bytes=96 * GIB)
    assert big["n_cpu_moe"] == 0 and "--n-cpu-moe" in big["argv"]
    small_gpu = tune(vram_bytes=4 * GIB)
    assert small_gpu["n_gpu_layers"] == 999 and small_gpu["n_cpu_moe"] == 47
    no_gpu = tune(vram_bytes=4 * GIB - 1)
    assert no_gpu["n_gpu_layers"] == 0 and no_gpu["n_cpu_moe"] is None


def test_tune_dense():
    r = tune(ram_bytes=16 * GIB, model=pl.MODEL_SMALL, requested_ctx=8192, kv_bytes_per_token=147456)
    assert r["ctx"] == 8192 and r["n_cpu_moe"] is None and r["n_gpu_layers"] == 0 and r["mlock"] is True
    g = tune(ram_bytes=16 * GIB, vram_bytes=12 * GIB, model=pl.MODEL_SMALL, requested_ctx=8192, kv_bytes_per_token=147456)
    assert g["n_gpu_layers"] == 36 and g["n_cpu_moe"] is None and "--n-cpu-moe" not in g["argv"]
    g2 = tune(ram_bytes=16 * GIB, vram_bytes=4 * GIB, model=pl.MODEL_SMALL, requested_ctx=8192, kv_bytes_per_token=147456)
    layer = SB // 36
    assert g2["n_gpu_layers"] == min(36, (4 * GIB - 3 * GIB) // layer) == 7


def test_tune_ctx_clamp():
    r = tune(ram_bytes=8 * GIB, model=pl.MODEL_SMALL, requested_ctx=32768, kv_bytes_per_token=147456)
    budget = 8 * GIB - 2 * GIB - SB
    assert r["ctx"] == (budget // 147456) // 256 * 256 == 9472 and r["warnings"] == []
    r = tune(ram_bytes=6 * GIB, model=pl.MODEL_SMALL, requested_ctx=32768, kv_bytes_per_token=147456)
    assert r["ctx"] == 2048 and r["warnings"] and all(CYR.search(w) for w in r["warnings"]) and r["mlock"] is False
    r = tune(ram_bytes=16 * GIB, model=pl.MODEL_NEXT)
    resident = NB // 4
    budget = 16 * GIB - 2 * GIB - resident
    assert r["ctx"] % 256 == 0 and r["ctx"] == min(32768, budget // 100_000 // 256 * 256) and r["mlock"] is False
    r = tune(requested_ctx=1000)
    assert r["ctx"] == 2048 and r["warnings"]
    r = tune(requested_ctx=3000)
    assert r["ctx"] == 2816


def test_tune_resident_rule_boundary():
    # MoE: model * 5 <= (ram - reserve) * 4 -> весь файл считается резидентным
    ram = 2 * GIB + NB * 5 // 4
    assert NB * 5 % 4 == 0
    r = tune(ram_bytes=ram, kv_bytes_per_token=1, requested_ctx=10 ** 12)
    assert r["ctx"] == (ram - 2 * GIB - NB) // 256 * 256
    r2 = tune(ram_bytes=ram - 1, kv_bytes_per_token=1, requested_ctx=10 ** 12)
    assert r2["ctx"] == (ram - 1 - 2 * GIB - NB // 4) // 256 * 256
    assert r2["ctx"] > r["ctx"]


def test_tune_threads_caps():
    r = tune(physical_cores=64, logical_threads=128)
    assert r["threads"] == 32 and r["threads_batch"] == 64
    r = tune(physical_cores=1, logical_threads=1)
    assert r["threads"] == 1 and r["threads_batch"] == 1


@pytest.mark.parametrize("kw", [dict(physical_cores=0), dict(logical_threads=4, physical_cores=8), dict(requested_ctx=0),
                                dict(kv_bytes_per_token=0), dict(ram_bytes=-1), dict(vram_bytes=-1),
                                dict(model={"id": "x", "kind": "weird", "bytes": 1, "layers": 1}),
                                dict(model={"id": "x", "kind": "moe", "bytes": 1, "layers": 0})])
def test_tune_bad(kw):
    with pytest.raises(pl.PerfError):
        tune(**kw)


def test_plan_bench():
    a = pl.plan_bench(model_path="/models/m.gguf", threads=8)
    assert a == ["llama-bench", "-m", "/models/m.gguf", "-t", "8", "-ngl", "0", "-p", "512", "-n", "128", "-r", "3", "-o", "json"]
    b = pl.plan_bench(model_path="/m.gguf", threads=4, n_gpu_layers=999, n_cpu_moe=26, prompt_tokens=256, gen_tokens=64, repetitions=1, binary="/usr/bin/llama-bench")
    assert b == ["/usr/bin/llama-bench", "-m", "/m.gguf", "-t", "4", "-ngl", "999", "--n-cpu-moe", "26", "-p", "256", "-n", "64", "-r", "1", "-o", "json"]
    assert "--n-cpu-moe" in pl.plan_bench(model_path="m", threads=1, n_cpu_moe=0)
    for kw in (dict(model_path=""), dict(threads=0), dict(prompt_tokens=0), dict(gen_tokens=0), dict(repetitions=0), dict(n_gpu_layers=-1), dict(n_cpu_moe=-1)):
        args = dict(model_path="m", threads=1)
        args.update(kw)
        with pytest.raises(pl.PerfError):
            pl.plan_bench(**args)


BENCH = json.dumps([
    {"n_prompt": 512, "n_gen": 0, "avg_ts": 100.0, "stddev_ts": 1.0},
    {"n_prompt": 0, "n_gen": 128, "avg_ts": 10.0, "stddev_ts": 0.1},
    {"n_prompt": 1024, "n_gen": 0, "avg_ts": 80.0, "stddev_ts": 1.0},
    {"n_prompt": 512, "n_gen": 128, "avg_ts": 55.5, "stddev_ts": 0.5},
])


def test_parse_bench():
    assert pl.parse_bench(BENCH) == {"pp_tps": 90.0, "tg_tps": 10.0, "rows": 4}
    assert pl.parse_bench("[]") == {"pp_tps": None, "tg_tps": None, "rows": 0}
    only = json.dumps([{"n_prompt": 512, "n_gen": 0, "avg_ts": 33.333}])
    assert pl.parse_bench(only) == {"pp_tps": 33.33, "tg_tps": None, "rows": 1}
    for bad in ("not json", "{}", '[{"n_prompt": 1}]', '[1]', ""):
        with pytest.raises(pl.PerfError):
            pl.parse_bench(bad)


def test_compare_bench():
    base = {"pp_tps": 100.0, "tg_tps": 10.0}
    r = pl.compare_bench(base, {"pp_tps": 96.0, "tg_tps": 10.0})
    assert r == {"ok": True, "regressions": [], "improvements": []}
    r = pl.compare_bench(base, {"pp_tps": 94.0, "tg_tps": 11.0})
    assert r["ok"] is False
    assert r["regressions"] == [{"metric": "pp_tps", "baseline": 100.0, "current": 94.0, "change": -0.06}]
    assert r["improvements"] == [{"metric": "tg_tps", "baseline": 10.0, "current": 11.0, "change": 0.1}]
    assert pl.compare_bench(base, {"pp_tps": 95.0, "tg_tps": 10.5})["ok"] is True
    assert pl.compare_bench(base, {"pp_tps": 90.0, "tg_tps": 10.0}, tolerance=0.2)["ok"] is True
    assert pl.compare_bench(base, {"pp_tps": None, "tg_tps": 5.0})["regressions"][0]["metric"] == "tg_tps"
    assert pl.compare_bench({"pp_tps": None, "tg_tps": None}, base) == {"ok": True, "regressions": [], "improvements": []}
    with pytest.raises(pl.PerfError):
        pl.compare_bench({"pp_tps": 0.0, "tg_tps": 1.0}, base)
    for t in (-0.1, 1.0):
        with pytest.raises(pl.PerfError):
            pl.compare_bench(base, base, tolerance=t)


def test_main(tmp_path, capsys):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(BENCH)
    slow = json.loads(BENCH)
    slow[1]["avg_ts"] = 5.0
    b.write_text(json.dumps(slow))
    assert pl.main(["parse-bench", "--file", str(a)]) == 0
    assert json.loads(capsys.readouterr().out)["pp_tps"] == 90.0
    assert pl.main(["compare", "--baseline", str(a), "--current", str(a)]) == 0
    capsys.readouterr()
    assert pl.main(["compare", "--baseline", str(a), "--current", str(b)]) == 1
    assert json.loads(capsys.readouterr().out)["regressions"][0]["metric"] == "tg_tps"
    assert pl.main(["parse-bench", "--file", str(tmp_path / "none")]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("nope")
    assert pl.main(["parse-bench", "--file", str(bad)]) == 2
    assert pl.main(["bogus"]) == 2


def test_bench_script():
    sh = WORK / "bench.sh"
    text = sh.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text
    assert "sudo" not in text and "/sys" not in text
    bash = shutil.which("bash")
    if bash:
        assert subprocess.run([bash, "-n", str(sh)]).returncode == 0

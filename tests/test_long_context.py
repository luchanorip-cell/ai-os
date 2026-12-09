"""Длинный контекст встроенной модели (TwIL-8B до 256K): геометрия из GGUF, YaRN, KV q8_0/q4_0, слоты, таймаут."""
import struct

import pytest

from aios import embedded
from test_expert_paging import _daemon, _gguf, _str

GiB = 1024 ** 3


def _u32(x: int) -> bytes:
    return struct.pack("<I", x)


def _granite(path, n_ctx=131072):
    tokens = struct.pack("<IQ", 8, 2) + _str("a") + _str("b")
    return _gguf(path, [
        ("general.architecture", 8, _str("granite")),
        ("tokenizer.ggml.tokens", 9, tokens),
        ("granite.block_count", 4, _u32(40)),
        ("granite.context_length", 4, _u32(n_ctx)),
        ("granite.embedding_length", 4, _u32(4096)),
        ("granite.attention.head_count", 4, _u32(32)),
        ("granite.attention.head_count_kv", 4, _u32(8)),
        ("granite.rope.freq_base", 6, struct.pack("<f", 1e7)),
    ])


def test_geometry_and_kv_size(tmp_path):
    g = embedded.model_geometry(str(_granite(tmp_path / "twil.gguf")))
    assert g == {"arch": "granite", "n_ctx_train": 131072, "n_layer": 40, "n_head_kv": 8,
                 "head_dim_k": 128, "head_dim_v": 128}
    assert embedded.kv_bytes_per_token(g) == 160 * 1024
    assert embedded.kv_bytes_per_token(g, "q8_0", "q8_0") == 85 * 1024
    assert embedded.kv_bytes_per_token(g, "q4_0", "q4_0") == 45 * 1024
    with pytest.raises(embedded.EmbeddedError):
        embedded.kv_bytes_per_token(g, "q3_k", "f16")
    assert embedded.model_geometry(str(tmp_path / "none.gguf")) is None
    assert embedded.gguf_expert_count(str(tmp_path / "twil.gguf")) == 0


def test_long_context_args_256k(tmp_path):
    g = embedded.model_geometry(str(_granite(tmp_path / "twil.gguf")))
    args, why = embedded.long_context_args(geom=g, ctx_size=262144, ram_total_bytes=12 * GiB,
                                           model_bytes=5347917568, user_args=[])
    assert args == ["--rope-scaling", "yarn", "--rope-scale", "2", "--yarn-orig-ctx", "131072",
                    "-fa", "on", "-ctk", "q4_0", "-ctv", "q4_0"]
    assert "YaRN x2" in why and "не помещается в RAM" in why
    args, why = embedded.long_context_args(geom=g, ctx_size=262144, ram_total_bytes=64 * GiB,
                                           model_bytes=5347917568, user_args=[])
    assert args[-4:] == ["-ctk", "q8_0", "-ctv", "q8_0"] and "не помещается" not in why
    assert embedded.long_context_args(geom=g, ctx_size=8192, ram_total_bytes=12 * GiB,
                                      model_bytes=5 * GiB, user_args=[]) == ([], "")
    # контекст в пределах обученного: без YaRN, но с FA и квантованным KV
    args, _ = embedded.long_context_args(geom=g, ctx_size=65536, ram_total_bytes=12 * GiB, model_bytes=5 * GiB,
                                         user_args=[])
    assert "--rope-scaling" not in args and "-fa" in args
    # флаги пользователя не дублируются
    args, _ = embedded.long_context_args(geom=g, ctx_size=262144, ram_total_bytes=12 * GiB, model_bytes=5 * GiB,
                                         user_args=["--rope-scale=4", "--flash-attn", "off", "-ctk", "f16"])
    assert args == []
    assert embedded.long_context_args(geom=None, ctx_size=262144, ram_total_bytes=1, model_bytes=1,
                                      user_args=[]) == ([], "")


def test_engine_plan_twil_256k(tmp_path, monkeypatch):
    d, models = _daemon(tmp_path, monkeypatch, 12)
    _granite(models / "TwIL-8B-Q4_K_M-balanced.gguf")
    d.cfg["engine"]["builtin"].update(model_file="TwIL-8B-Q4_K_M-balanced.gguf", ctx_size=262144)
    plan = d.engine_plan()
    argv = plan["argv"]
    assert argv[argv.index("-c") + 1] == "262144"
    assert argv[argv.index("--rope-scale") + 1] == "2" and argv[argv.index("-ctk") + 1] == "q4_0"
    assert "--n-cpu-moe" not in argv and "--cpu-moe" not in argv  # плотная модель
    assert argv[argv.index("-np") + 1] == "2" and "--kv-unified" in argv
    d.cfg["engine"]["builtin"]["long_context"] = False
    assert "--rope-scaling" not in d.engine_plan()["argv"]


def test_service_requests_use_slot_1(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["backend"] = "builtin"
    d.engine_info = {"ctx_size": 32768, "argv": ["llama-server", "-np", "2", "--kv-unified"]}
    d.model_ids = ["m"]
    sent = []
    d.post_with_retry = lambda body: (sent.append(body), {"choices": [{"message": {"content": "ok"}}]})[1]
    d._slot0_dirty = False
    d.complete([{"role": "user", "content": "x"}], use_tools=False, service=True)
    assert sent[-1]["id_slot"] == 1 and not d._slot0_dirty
    d.complete([{"role": "user", "content": "x"}], use_tools=False)
    assert sent[-1]["id_slot"] == 0 and d._slot0_dirty
    d.complete([{"role": "user", "content": "x"}], use_tools=False, warmup=True)
    assert sent[-1]["max_tokens"] == 1
    # один слот (старый движок) — служебный запрос тоже в слот 0
    d.engine_info = {"ctx_size": 8192, "argv": ["llama-server", "-np", "1"]}
    d.complete([{"role": "user", "content": "x"}], use_tools=False, service=True)
    assert sent[-1]["id_slot"] == 0


def test_engine_stop_saves_only_after_chat(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["backend"] = "builtin"
    calls = []
    d.slot_action = lambda action, timeout=120: (calls.append(action), {"n_saved": 1})[1]

    class P:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, t):
            return 0

    d.engine_proc, d._slot0_dirty = P(), False
    d.engine_stop()
    assert calls == []
    d.engine_proc, d._slot0_dirty = P(), True
    d.engine_stop()
    assert calls == ["save"] and d._slot0_dirty is False


def test_local_timeout_and_ctx_command(tmp_path, monkeypatch):
    d, models = _daemon(tmp_path, monkeypatch, 12)
    assert d.local_timeout() == 3600
    d.cfg["engine"]["builtin"]["request_timeout_s"] = 900
    assert d.local_timeout() == 900
    _granite(models / "t.gguf")
    d.cfg["engine"]["builtin"]["model_file"] = "t.gguf"
    d.cfg["engine"]["backend"] = "openai"  # без перезапуска движка в тесте
    d.snapshot = lambda reason: {"ok": True}
    d.save_cfg = lambda: None
    msg = d.set_ctx("256k")
    assert d.cfg["engine"]["builtin"]["ctx_size"] == 262144 and "262144" in msg and "YaRN" in msg
    assert "2048" in d.set_ctx("12")
    d.set_ctx("auto")
    assert "ctx_size" not in d.cfg["engine"]["builtin"]

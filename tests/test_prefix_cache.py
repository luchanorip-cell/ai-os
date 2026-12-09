"""Кэш префикса встроенного llama-server: флаги движка, стабильный порядок инструментов, поля запроса."""
import struct

from aios import embedded
from test_expert_paging import _daemon, _gguf


def test_prefix_cache_args_default_and_user_override():
    assert embedded.prefix_cache_args(slot_dir="/s", user_args=[]) == \
        ["--slot-save-path", "/s", "--ctx-checkpoints", "4", "--cache-ram", "0", "--kv-unified"]
    assert embedded.prefix_cache_args(slot_dir="/s", user_args=["-ctxcp", "8", "--cache-ram=0", "-np", "1"]) == \
        ["--slot-save-path", "/s"]
    assert embedded.prefix_cache_args(slot_dir="", user_args=[], service_slot=False) == \
        ["--ctx-checkpoints", "4", "--cache-ram", "0"]


def test_engine_plan_adds_prefix_cache_flags(tmp_path, monkeypatch):
    d, models = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["builtin"]["model_file"] = "moe.gguf"
    _gguf(models / "moe.gguf", [("qwen3next.expert_count", 4, struct.pack("<I", 512))])
    argv = d.engine_plan()["argv"]
    assert argv[argv.index("--slot-save-path") + 1] == str(tmp_path / "slots")
    assert (tmp_path / "slots").is_dir()
    assert argv[argv.index("--ctx-checkpoints") + 1] == "4"
    assert argv[argv.index("--cache-ram") + 1] == "0"
    assert "--kv-unified" in argv and argv[argv.index("-np") + 1] == "2"
    d.cfg["engine"]["builtin"]["prefix_cache"] = False
    argv = d.engine_plan()["argv"]
    assert not {"--slot-save-path", "--ctx-checkpoints", "--cache-ram", "--kv-unified"} & set(argv)
    assert argv[argv.index("-np") + 1] == "1"


def test_tools_sorted_and_slim_flag(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["backend"] = "builtin"
    d.engine_info = {"ctx_size": 32768}
    names = [t["function"]["name"] for t in d.tools_for_ctx()]
    assert names == sorted(names) and len(names) == len(d.tools_openai)
    d.cfg["engine"]["builtin"]["slim_tools"] = True
    slim = [t["function"]["name"] for t in d.tools_for_ctx()]
    assert slim and set(slim) <= set(d.CORE_TOOLS) and len(slim) < len(names) and slim == sorted(slim)


def test_complete_sends_cache_fields_only_for_builtin(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["backend"] = "builtin"
    d.engine_info = {"ctx_size": 32768}
    d.model_ids = ["m"]
    sent = []
    d.post_with_retry = lambda body: (sent.append(body), {"choices": [{"message": {"content": "ok"}}]})[1]
    d.complete([{"role": "user", "content": "test"}], use_tools=False)
    assert sent[-1]["cache_prompt"] is True and sent[-1]["id_slot"] == 0
    d.cfg["engine"]["builtin"]["prefix_cache"] = False
    d.complete([{"role": "user", "content": "test"}], use_tools=False)
    assert "cache_prompt" not in sent[-1] and "id_slot" not in sent[-1]


def test_slim_tools_auto_for_cpu_only_engine(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path, monkeypatch, 20)
    d.cfg["engine"]["backend"] = "builtin"
    full = len(d.tools_openai)
    d.engine_info = {"ctx_size": 262144, "argv": ["/usr/bin/llama-server", "-ngl", "0", "-c", "262144"]}
    cpu = [t["function"]["name"] for t in d.tools_for_ctx()]
    assert set(cpu) <= set(d.CORE_TOOLS) and len(cpu) < full
    d.engine_info = {"ctx_size": 262144, "argv": ["/usr/bin/llama-server", "-ngl", "99", "-c", "262144"]}
    assert len(d.tools_for_ctx()) == full
    d.cfg["engine"]["builtin"]["slim_tools"] = False
    d.engine_info = {"ctx_size": 262144, "argv": ["/usr/bin/llama-server", "-ngl", "0"]}
    assert len(d.tools_for_ctx()) == full

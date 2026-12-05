"""Набор инструментов под контекст встроенной модели."""
from test_expert_paging import _daemon  # noqa: E402


def test_full_toolset_not_sent_into_8k_builtin_ctx(tmp_path, monkeypatch):
    """Qwen3-1.7B при ctx 8192: полный набор инструментов + промпт давали 8815 токенов (HTTP 400)."""
    d, _ = _daemon(tmp_path, monkeypatch, 6)
    d.cfg["engine"]["backend"] = "builtin"
    full = d.tools_openai
    assert d.tools_tokens(full) > 4096
    d.engine_info = {"ctx_size": 8192}
    names = {t["function"]["name"] for t in d.tools_for_ctx()}
    assert names and names <= set(d.CORE_TOOLS)
    d.engine_info = {"ctx_size": 32768}
    assert len(d.tools_for_ctx()) == len(full)

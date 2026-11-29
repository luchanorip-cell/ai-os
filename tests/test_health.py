import pytest

from aios.health import (
    HealthError,
    build_server_argv,
    classify_health,
    models_url,
    wait_until_healthy,
)


def test_models_url() -> None:
    assert models_url("http://127.0.0.1:8080/v1") == "http://127.0.0.1:8080/v1/models"
    assert models_url("http://127.0.0.1:8080/v1/") == "http://127.0.0.1:8080/v1/models"
    assert models_url("http://h:1/v1/models") == "http://h:1/v1/models"
    assert models_url("http://h:1") == "http://h:1/v1/models"
    with pytest.raises(HealthError):
        models_url("  ")


def test_classify() -> None:
    ok_payload = {"data": [{"id": "Qwen3-Next-80B-A3B-Instruct"}]}
    assert classify_health(200, ok_payload) == "ok"
    assert classify_health(200, {"data": []}) == "unhealthy"
    assert classify_health(503, ok_payload) == "down"
    assert classify_health(0, ok_payload) == "down"
    assert classify_health(404, ok_payload) == "unhealthy"


def test_wait_success_on_second_try() -> None:
    calls = {"n": 0}

    def fetch(url: str):
        calls["n"] += 1
        assert url.endswith("/models")
        if calls["n"] == 1:
            return 503, {}
        return 200, {"data": [{"id": "qwen"}]}

    result = wait_until_healthy(fetch, url="http://x/v1/models", attempts=3)
    assert result == {"ok": True, "attempts": 2, "status": "ok"}
    assert calls["n"] == 2


def test_wait_exceptions_are_down() -> None:
    def fetch(url: str):
        raise OSError("nope")

    result = wait_until_healthy(fetch, url="http://x/v1/models", attempts=2)
    assert result["ok"] is False
    assert result["attempts"] == 2
    assert result["status"] == "down"
    with pytest.raises(HealthError):
        wait_until_healthy(fetch, url="http://x/v1/models", attempts=0)


def test_argv() -> None:
    cmd = build_server_argv(
        binary="llama-server",
        model_file="/var/lib/aios/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
        n_gpu_layers=0,
        cpu_moe=True,
        extra_args=["--jinja"],
    )
    assert cmd[0:3] == ["llama-server", "-m", "/var/lib/aios/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"]
    assert cmd[cmd.index("-ngl") + 1] == "0"
    assert "--cpu-moe" in cmd
    assert cmd[-1] == "--jinja"
    with pytest.raises(HealthError):
        build_server_argv(binary="llama-server", model_file="", port=8080)
    with pytest.raises(HealthError):
        build_server_argv(binary="llama-server", model_file="m.gguf", port=0)

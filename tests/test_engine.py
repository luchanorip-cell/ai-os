import pytest

from aios.engine import (
    LauncherError,
    build_llama_server_cmd,
    is_models_payload_healthy,
    model_path,
    openai_v1_base,
)


def local_cfg(**overrides):
    cfg = {
        "engine": {
            "backend": "local",
            "local": {
                "binary": "/usr/local/bin/llama-server",
                "models_dir": "/var/lib/aios/models",
                "model_file": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
                "host": "127.0.0.1",
                "port": 8080,
                "n_gpu_layers": 99,
                "n_cpu_moe": None,
                "cpu_moe": False,
                "ctx_size": 8192,
                "extra_args": ["--jinja", "-fa", "on"],
            },
        }
    }
    cfg["engine"]["local"].update(overrides)
    return cfg


def test_model_path() -> None:
    assert model_path(local_cfg()) == (
        "/var/lib/aios/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf"
    )


def test_cmd_basic_order() -> None:
    cmd = build_llama_server_cmd(local_cfg())
    assert cmd[:12] == [
        "/usr/local/bin/llama-server",
        "-m",
        "/var/lib/aios/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
        "--host",
        "127.0.0.1",
        "--port",
        "8080",
        "-ngl",
        "99",
        "-c",
        "8192",
        "--jinja",
    ]
    assert cmd[-2:] == ["-fa", "on"]
    assert "--n-cpu-moe" not in cmd
    assert "--cpu-moe" not in cmd


def test_cmd_n_cpu_moe_zero() -> None:
    cmd = build_llama_server_cmd(local_cfg(n_cpu_moe=0, extra_args=[]))
    assert cmd[-2:] == ["--n-cpu-moe", "0"]


def test_cmd_cpu_moe() -> None:
    cmd = build_llama_server_cmd(local_cfg(cpu_moe=True, n_cpu_moe=12, extra_args=["--jinja"]))
    i = cmd.index("--n-cpu-moe")
    assert cmd[i:i + 2] == ["--n-cpu-moe", "12"]
    assert cmd[i + 2] == "--cpu-moe"
    assert cmd[-1] == "--jinja"


def test_cmd_rejects_openai_backend() -> None:
    cfg = {"engine": {"backend": "openai", "openai": {"base_url": "http://x/v1"}}}
    with pytest.raises(LauncherError):
        build_llama_server_cmd(cfg)


def test_v1_base_local() -> None:
    assert openai_v1_base(local_cfg()) == "http://127.0.0.1:8080/v1"


def test_v1_base_openai_adds_suffix() -> None:
    cfg = {"engine": {"backend": "openai", "openai": {"base_url": "https://api.example.com/"}}}
    assert openai_v1_base(cfg) == "https://api.example.com/v1"


def test_v1_base_openai_already_v1() -> None:
    cfg = {"engine": {"backend": "openai", "openai": {"base_url": "http://127.0.0.1:8010/v1/"}}}
    assert openai_v1_base(cfg) == "http://127.0.0.1:8010/v1"


def test_healthy_payload() -> None:
    assert is_models_payload_healthy({"data": [{"id": "qwen"}]}) is True
    assert is_models_payload_healthy({"data": []}) is False
    assert is_models_payload_healthy({"data": [{}]}) is False
    assert is_models_payload_healthy("nope") is False

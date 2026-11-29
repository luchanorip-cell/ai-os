import textwrap
from pathlib import Path

import pytest

from aios.config import ConfigError, load_config


VALID = textwrap.dedent(
    """\
    instance_id: aios-dev
    engine:
      backend: local
      local:
        binary: llama-server
        models_dir: /var/lib/aios/models
        model_file: Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf
        host: 127.0.0.1
        port: 8080
        n_gpu_layers: 99
        n_cpu_moe: null
        cpu_moe: false
        ctx_size: 8192
        extra_args: ["--jinja"]
      openai:
        base_url: http://127.0.0.1:8080/v1
        api_key_env: AIOS_API_KEY
        model: Qwen3-Next-80B-A3B-Instruct
    snapshots:
      enabled: true
      subvolume: /
      snapshot_dir: /.snapshots
      prefix: aios
      require_success: true
    journal:
      path: /var/log/aios/actions.jsonl
    tools:
      kernel_experiments: nested-qemu-only
    chat:
      tty: true
      web:
        enabled: true
        host: 127.0.0.1
        port: 9080
    """
)


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "aios.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_load_valid_local(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, VALID))
    assert cfg["instance_id"] == "aios-dev"
    assert cfg["engine"]["backend"] == "local"
    local = cfg["engine"]["local"]
    assert local["port"] == 8080
    assert local["n_cpu_moe"] is None
    assert local["cpu_moe"] is False
    assert local["extra_args"] == ["--jinja"]
    assert cfg["tools"]["kernel_experiments"] == "nested-qemu-only"
    assert cfg["chat"]["web"]["port"] == 9080


def test_default_extra_args(tmp_path: Path) -> None:
    text = VALID.replace('    extra_args: ["--jinja"]\n', "")
    cfg = load_config(write(tmp_path, text))
    assert cfg["engine"]["local"]["extra_args"] == []


def test_openai_backend(tmp_path: Path) -> None:
    text = VALID.replace("backend: local", "backend: openai")
    cfg = load_config(write(tmp_path, text))
    assert cfg["engine"]["backend"] == "openai"
    assert cfg["engine"]["openai"]["base_url"].startswith("http://")


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "no-such.yaml")


def test_unknown_top_level_key(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID + "unexpected: 1\n"))


def test_empty_instance_id(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID.replace("aios-dev", "  ")))


def test_bad_backend(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID.replace("backend: local", "backend: ring0")))


def test_model_file_must_be_basename(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(
            write(
                tmp_path,
                VALID.replace(
                    "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
                    "../escape.gguf",
                ),
            )
        )


def test_port_out_of_range(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID.replace("port: 8080", "port: 70000")))


def test_string_instead_of_int_port(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID.replace("port: 8080", "port: '8080'")))


def test_api_key_in_file_forbidden(tmp_path: Path) -> None:
    text = VALID.replace(
        "api_key_env: AIOS_API_KEY",
        "api_key_env: AIOS_API_KEY\n      api_key: sk-secret",
    )
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, text))


def test_bad_kernel_policy(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(
            write(
                tmp_path,
                VALID.replace("nested-qemu-only", "allow-on-host"),
            )
        )


def test_snapshots_disabled_skips_paths(tmp_path: Path) -> None:
    text = VALID.replace("enabled: true", "enabled: false", 1)
    # первый enabled — snapshots (chat.web тоже имеет enabled: true позже)
    cfg = load_config(write(tmp_path, text))
    assert cfg["snapshots"]["enabled"] is False


def test_openai_bad_url(tmp_path: Path) -> None:
    text = VALID.replace("backend: local", "backend: openai").replace(
        "http://127.0.0.1:8080/v1", "ftp://example"
    )
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, text))


def test_memory_section_from_installer(tmp_path: Path) -> None:
    # установщик дописывает путь к модели эмбеддингов; раньше из-за этого весь конфиг отвергался
    cfg = load_config(write(tmp_path, VALID + "memory:\n  embed_model: /models/embed/e5.gguf\n"))
    assert cfg["memory"]["embed_model"] == "/models/embed/e5.gguf"

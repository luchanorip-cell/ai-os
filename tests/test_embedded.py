import pytest

from aios.embedded import (
    DEFAULT_BINARY,
    MODELS_MOUNT,
    MODELS_SUBVOL,
    EmbeddedError,
    build_builtin_argv,
    engine_status,
    plan_build_llama,
    plan_install_into_initramfs,
    render_builtin_yaml,
    tune_engine,
    weights_status,
)

GiB = 1024 ** 3


def test_constants() -> None:
    assert MODELS_SUBVOL == "@models"
    assert MODELS_MOUNT == "/models"
    assert DEFAULT_BINARY == "/usr/bin/llama-server"


def test_plan_build_and_install() -> None:
    cmds = plan_build_llama(src="/src/llama.cpp", prefix="/opt/llama", jobs=8)
    flat = " ".join(" ".join(c) for c in cmds)
    assert any(c and c[0] == "cmake" for c in cmds)
    assert "GGML_AVX2=ON" in flat or "-DGGML_AVX2=ON" in flat
    assert "GGML_CUDA=OFF" in flat or "-DGGML_CUDA=OFF" in flat
    assert "BUILD_SHARED_LIBS=OFF" in flat or "-DBUILD_SHARED_LIBS=OFF" in flat
    assert "llama-server" in flat
    assert "/opt/llama" in flat and "/src/llama.cpp" in flat
    assert "GGML_CUDA=ON" not in flat and "GGML_VULKAN=ON" not in flat and "GGML_METAL=ON" not in flat
    inst = plan_install_into_initramfs(prefix="/opt/llama", staging_dir="/tmp/initrd")
    inst_flat = " ".join(" ".join(c) for c in inst)
    assert "/tmp/initrd/usr/bin/llama-server" in inst_flat
    assert any(c[0] in {"cp", "install"} for c in inst)
    with pytest.raises(EmbeddedError):
        plan_build_llama(src="", prefix="/opt/llama", jobs=1)
    with pytest.raises(EmbeddedError):
        plan_build_llama(src="/src", prefix="/opt", jobs=0)


def test_tune_engine() -> None:
    low = tune_engine(ram_bytes=2 * GiB, cpu_count=2, disk_free_bytes=100 * GiB)
    assert low["n_gpu_layers"] == 0 and low["threads"] == 2
    assert low["ctx_size"] == 2048 and low["cpu_moe"] is True and low["n_cpu_moe"] is None
    assert low["reason"].strip()
    mid = tune_engine(ram_bytes=8 * GiB, cpu_count=4, disk_free_bytes=100 * GiB)
    assert mid["ctx_size"] == 4096 and mid["cpu_moe"] is False and mid["n_cpu_moe"] == 32
    high = tune_engine(ram_bytes=16 * GiB, cpu_count=8, disk_free_bytes=200 * GiB)
    assert high["ctx_size"] == 8192 and high["cpu_moe"] is False and high["n_cpu_moe"] == 8
    with pytest.raises(EmbeddedError):
        tune_engine(ram_bytes=8 * GiB, cpu_count=0, disk_free_bytes=1)


def test_weights_and_engine_status() -> None:
    missing = weights_status(model_path="/models/qwen.gguf", exists=False, size_bytes=None)
    assert missing["ok"] is False and missing["code"] == "missing" and missing["message"].strip()
    empty = weights_status(model_path="/models/qwen.gguf", exists=True, size_bytes=0)
    assert empty["ok"] is False and empty["code"] == "empty"
    ok = weights_status(model_path="/models/qwen.gguf", exists=True, size_bytes=48410988384)
    assert ok["ok"] is True and ok["code"] == "ok"
    st = engine_status(weights=missing, health={"ok": True, "status": "ok"})
    assert st["ok"] is False and st["code"] == "missing"
    ready = engine_status(weights=ok, health={"ok": True, "status": "ok"})
    assert ready["ok"] is True and ready["code"] == "ok"
    down = engine_status(weights=ok, health={"ok": False, "status": "down"})
    assert down["ok"] is False and down["code"] == "down"
    noh = engine_status(weights=ok, health=None)
    assert noh["ok"] is False and noh["code"] == "no_health"
    with pytest.raises(EmbeddedError):
        weights_status(model_path="  ", exists=True, size_bytes=1)


def test_argv_and_yaml() -> None:
    cmd = build_builtin_argv(
        binary="/usr/bin/llama-server",
        model_path="/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
        threads=4,
        ctx_size=4096,
        n_cpu_moe=32,
        extra_args=["--jinja"],
    )
    assert cmd[0:3] == [
        "/usr/bin/llama-server",
        "-m",
        "/models/Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf",
    ]
    assert cmd[cmd.index("-ngl") + 1] == "0"
    assert cmd[cmd.index("--threads") + 1] == "4"
    assert "--n-cpu-moe" in cmd and cmd[cmd.index("--n-cpu-moe") + 1] == "32"
    assert cmd[-1] == "--jinja"
    assert "--no-mmap" not in cmd
    moe = build_builtin_argv(
        binary="/usr/bin/llama-server", model_path="/models/m.gguf", threads=1, ctx_size=2048, cpu_moe=True
    )
    assert "--cpu-moe" in moe
    with pytest.raises(EmbeddedError):
        build_builtin_argv(binary="llama-server", model_path="/models/m.gguf", threads=1, ctx_size=0)
    yaml_text = render_builtin_yaml(model_file="Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf")
    assert "builtin" in yaml_text
    assert "/models" in yaml_text
    assert "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf" in yaml_text
    assert "api_key:" not in yaml_text.replace("api_key_env", "")
    with pytest.raises(EmbeddedError):
        render_builtin_yaml(model_file="")

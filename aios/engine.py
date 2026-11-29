"""Сборка argv и адресов для OpenAI-совместимого движка."""

from __future__ import annotations

import posixpath
from typing import Any


class LauncherError(Exception):
    """Невозможно построить корректную конфигурацию запуска."""


def _engine(cfg: dict) -> tuple[dict, str]:
    try:
        engine = cfg["engine"]
        if not isinstance(engine, dict):
            raise TypeError
        backend = engine["backend"]
        if not isinstance(backend, str):
            raise TypeError
        return engine, backend
    except (KeyError, TypeError, AttributeError) as exc:
        raise LauncherError("Некорректная секция engine") from exc


def _local(cfg: dict) -> dict:
    engine, backend = _engine(cfg)
    if backend != "local":
        raise LauncherError("Локальная команда доступна только для backend=local")
    try:
        local = engine["local"]
        if not isinstance(local, dict):
            raise TypeError
        return local
    except (KeyError, TypeError) as exc:
        raise LauncherError("Отсутствует корректная секция engine.local") from exc


def model_path(cfg: dict) -> str:
    """Объединить каталог моделей и имя файла POSIX-путём."""
    local = _local(cfg)
    try:
        models_dir = local["models_dir"]
        model_file = local["model_file"]
        if not isinstance(models_dir, str) or not models_dir.strip():
            raise TypeError
        if not isinstance(model_file, str) or not model_file.strip():
            raise TypeError
        if "/" in model_file or "\\" in model_file or ".." in model_file:
            raise ValueError
        return posixpath.join(models_dir, model_file)
    except (KeyError, TypeError, ValueError) as exc:
        raise LauncherError("Некорректный путь модели") from exc


def build_llama_server_cmd(cfg: dict) -> list[str]:
    """Собрать безопасный argv без shell-интерпретации."""
    local = _local(cfg)
    try:
        binary = local["binary"]
        host = local["host"]
        port = local["port"]
        n_gpu_layers = local["n_gpu_layers"]
        ctx_size = local["ctx_size"]
        if not all(isinstance(value, str) and value.strip() for value in (binary, host)):
            raise TypeError
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError
        if isinstance(n_gpu_layers, bool) or not isinstance(n_gpu_layers, int) or n_gpu_layers < 0:
            raise ValueError
        if isinstance(ctx_size, bool) or not isinstance(ctx_size, int) or ctx_size < 1:
            raise ValueError
        extra_args = local.get("extra_args", [])
        if not isinstance(extra_args, list) or any(not isinstance(arg, str) for arg in extra_args):
            raise TypeError
        cmd = [
            binary,
            "-m",
            model_path(cfg),
            "--host",
            host,
            "--port",
            str(port),
            "-ngl",
            str(n_gpu_layers),
            "-c",
            str(ctx_size),
        ]
        n_cpu_moe = local.get("n_cpu_moe")
        if n_cpu_moe is not None:
            if isinstance(n_cpu_moe, bool) or not isinstance(n_cpu_moe, int) or n_cpu_moe < 0:
                raise ValueError
            cmd.extend(["--n-cpu-moe", str(n_cpu_moe)])
        cpu_moe = local.get("cpu_moe", False)
        if not isinstance(cpu_moe, bool):
            raise TypeError
        if cpu_moe:
            cmd.append("--cpu-moe")
        cmd.extend(extra_args)
        return cmd
    except LauncherError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise LauncherError("Некорректные параметры локального движка") from exc


def openai_v1_base(cfg: dict) -> str:
    """Вернуть URL корня API, заканчивающийся на /v1."""
    engine, backend = _engine(cfg)
    if backend == "local":
        local = _local(cfg)
        try:
            host = local["host"]
            port = local["port"]
            if not isinstance(host, str) or not host.strip():
                raise TypeError
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ValueError
            return f"http://{host}:{port}/v1"
        except (KeyError, TypeError, ValueError) as exc:
            raise LauncherError("Некорректные параметры локального API") from exc
    if backend == "builtin":
        block = engine.get("builtin") or {}
        port = block.get("port", 8080)
        return f"http://127.0.0.1:{port}/v1"
    if backend == "openai":
        try:
            block = engine["openai"]
            if not isinstance(block, dict):
                raise TypeError
            base_url = block["base_url"]
            if not isinstance(base_url, str) or not base_url.strip():
                raise TypeError
            base_url = base_url.rstrip("/")
            return base_url if base_url.endswith("/v1") else f"{base_url}/v1"
        except (KeyError, TypeError, AttributeError) as exc:
            raise LauncherError("Некорректный engine.openai.base_url") from exc
    raise LauncherError(f"Неизвестный backend: {backend}")


def is_models_payload_healthy(payload: Any) -> bool:
    """Проверить наличие хотя бы одной модели с непустым строковым id."""
    if not isinstance(payload, dict):
        return False
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        return False
    return all(
        isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and bool(item["id"].strip())
        for item in data
    )

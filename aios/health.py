from __future__ import annotations

from typing import Any, Callable


class HealthError(Exception):
    """Ошибка конфигурации или проверки здоровья llama-server."""


def models_url(base_v1: str) -> str:
    """URL GET /v1/models без хвостового слэша."""
    if not isinstance(base_v1, str):
        raise HealthError("base_v1 должен быть строкой")
    cleaned = base_v1.strip().rstrip("/")
    if not cleaned:
        raise HealthError("base_v1 не может быть пустым")
    if cleaned.endswith("/v1/models"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/models"
    return f"{cleaned}/v1/models"


def classify_health(status_code: int, payload: object) -> str:
    """Вернуть 'ok', 'unhealthy' или 'down'."""
    if status_code <= 0 or status_code >= 500:
        return "down"
    if status_code != 200:
        return "unhealthy"
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list) and len(data) > 0:
            if all(
                isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and bool(item["id"].strip())
                for item in data
            ):
                return "ok"
    return "unhealthy"


def wait_until_healthy(
    fetch: Callable[[str], tuple[int, object]],
    *,
    url: str,
    attempts: int,
    ok_need: int = 1,
) -> dict[str, Any]:
    """Вызвать fetch(url) до success или исчерпания попыток."""
    if attempts < 1:
        raise HealthError("attempts должен быть >= 1")
    if ok_need < 1:
        raise HealthError("ok_need должен быть >= 1")

    last_status = "down"
    consecutive_ok = 0
    for idx in range(1, attempts + 1):
        try:
            code, payload = fetch(url)
            last_status = classify_health(code, payload)
        except Exception:
            last_status = "down"

        if last_status == "ok":
            consecutive_ok += 1
            if consecutive_ok >= ok_need:
                return {"ok": True, "attempts": idx, "status": "ok"}
        else:
            consecutive_ok = 0

    return {"ok": False, "attempts": attempts, "status": last_status}


def build_server_argv(
    *,
    binary: str,
    model_file: str,
    host: str = "127.0.0.1",
    port: int = 8080,
    n_gpu_layers: int = 0,
    n_cpu_moe: int | None = None,
    cpu_moe: bool = False,
    ctx_size: int = 8192,
    extra_args: list[str] | None = None,
) -> list[str]:
    if not isinstance(binary, str) or not binary.strip():
        raise HealthError("binary не может быть пустым")
    if not isinstance(model_file, str) or not model_file.strip():
        raise HealthError("model_file не может быть пустым")
    if not (1 <= port <= 65535):
        raise HealthError("port должен быть в диапазоне 1..65535")
    if ctx_size < 1:
        raise HealthError("ctx_size должен быть >= 1")
    if n_gpu_layers < 0:
        raise HealthError("n_gpu_layers должен быть >= 0")

    argv = [
        binary,
        "-m",
        model_file,
        "--host",
        host,
        "--port",
        str(port),
        "-ngl",
        str(n_gpu_layers),
        "-c",
        str(ctx_size),
    ]
    if n_cpu_moe is not None:
        argv.extend(["--n-cpu-moe", str(n_cpu_moe)])
    if cpu_moe:
        argv.append("--cpu-moe")
    if extra_args:
        argv.extend(extra_args)
    return argv

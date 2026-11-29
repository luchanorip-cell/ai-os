"""Политика настройки llama.cpp и анализ заранее записанных бенчмарков."""

import argparse
import json
import math
import re
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean

GIB = 1024 ** 3
MODEL_NEXT = dict(id="qwen3-next-80b-a3b", kind="moe", bytes=48410988384, layers=48)
MODEL_SMALL = dict(id="qwen3-8b", kind="dense", bytes=5027783488, layers=36)
MLOCK_MARGIN = 0.10
MIN_CTX = 2048
GPU_RESERVE_BYTES = 3 * GIB
MIN_GPU_BYTES = 4 * GIB
_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_DEVICE = re.compile(r"(?:nvme[0-9]+n[0-9]+|(?:sd|vd|xvd)[a-z]+)")
_DEVICES = ("nvme", "ssd", "hdd", "virtio")
_MODEL_KINDS = ("moe", "dense")
_METRICS = ("pp_tps", "tg_tps")


class PerfError(Exception):
    """Недопустимые входные данные политики или бенчмарка."""


def _integer(name: str, value: int, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise PerfError(f"Параметр {name} должен быть целым числом не меньше {minimum}.")
    return value


def plan_memory(*, ram_bytes: int, model_bytes: int, kv_bytes: int, os_reserve_bytes: int = 2 * GIB) -> dict:
    _integer("ram_bytes", ram_bytes)
    _integer("model_bytes", model_bytes, 1)
    _integer("kv_bytes", kv_bytes)
    _integer("os_reserve_bytes", os_reserve_bytes)
    headroom = ram_bytes - os_reserve_bytes - kv_bytes - model_bytes
    lock = headroom >= int(model_bytes * MLOCK_MARGIN)
    if lock:
        reason = "После размещения модели, KV-кэша и резерва ОС остаётся запас для закрепления весов."
    else:
        reason = "Запаса RAM недостаточно для закрепления всех весов; оставляем страницы вытесняемыми."
    return dict(mlock=lock, headroom_bytes=headroom,
                memlock_limit_bytes=model_bytes + kv_bytes + GIB if lock else None,
                thp="madvise", reason=reason)


def render_limits(memlock_bytes: int | None, user: str = "aiosd") -> str:
    if not isinstance(user, str) or not _USER.fullmatch(user):
        raise PerfError("Недопустимое имя пользователя для limits.conf.")
    if memlock_bytes is None:
        return ""
    kib = (_integer("memlock_bytes", memlock_bytes, 1) + 1023) // 1024
    return f"{user} soft memlock {kib}\n{user} hard memlock {kib}\n"


def plan_thp() -> dict:
    base = "/sys/kernel/mm/transparent_hugepage"
    return {"writes": [dict(path=base + "/enabled", value="madvise"),
                       dict(path=base + "/defrag", value="defer+madvise")]}


def plan_io(*, device: str, device_type: str, model_kind: str) -> dict:
    if not isinstance(device, str) or not _DEVICE.fullmatch(device):
        raise PerfError("Укажите имя целого блочного устройства без пути или номера раздела.")
    if device_type not in _DEVICES or model_kind not in _MODEL_KINDS:
        raise PerfError("Неизвестный тип устройства или модели.")
    if model_kind == "moe":
        read_ahead = 512 if device_type == "hdd" else 128
    else:
        read_ahead = 2048 if device_type == "hdd" else 1024
    scheduler = "none" if device_type in ("nvme", "virtio") else "mq-deadline"
    queue = f"/sys/block/{device}/queue"
    return dict(read_ahead_kb=read_ahead, scheduler=scheduler, writes=[
        dict(path=queue + "/scheduler", value=scheduler),
        dict(path=queue + "/read_ahead_kb", value=str(read_ahead)),
    ])


def tune_llama(*, ram_bytes: int, vram_bytes: int, physical_cores: int, logical_threads: int,
               model: dict, requested_ctx: int, kv_bytes_per_token: int, os_reserve_bytes: int = 2 * GIB) -> dict:
    _integer("ram_bytes", ram_bytes)
    _integer("vram_bytes", vram_bytes)
    _integer("physical_cores", physical_cores, 1)
    _integer("logical_threads", logical_threads, physical_cores)
    _integer("requested_ctx", requested_ctx, 1)
    _integer("kv_bytes_per_token", kv_bytes_per_token, 1)
    _integer("os_reserve_bytes", os_reserve_bytes)
    if not isinstance(model, dict) or model.get("kind") not in _MODEL_KINDS:
        raise PerfError("Укажите модель вида moe или dense.")
    size = _integer("model.bytes", model.get("bytes"), 1)
    layers = _integer("model.layers", model.get("layers"), 1)
    moe = model["kind"] == "moe"
    threads, threads_batch = min(physical_cores, 32), min(logical_threads, 64)

    model_budget = ram_bytes - os_reserve_bytes
    resident = size // 4 if moe and size * 5 > model_budget * 4 else size
    max_tokens = max(0, (model_budget - resident) // kv_bytes_per_token)
    ctx = (min(requested_ctx, max_tokens) // 256) * 256
    warnings = []
    if ctx < MIN_CTX:
        ctx = MIN_CTX
        warnings.append("Расчётный контекст ниже минимума; выбран минимальный размер, памяти может не хватить.")

    n_gpu_layers, n_cpu_moe = 0, None
    if vram_bytes >= MIN_GPU_BYTES:
        layer_bytes = max(1, size // layers)
        layers_on_gpu = min(layers, max(0, vram_bytes - GPU_RESERVE_BYTES) // layer_bytes)
        n_gpu_layers = 999 if moe else layers_on_gpu
        if moe:
            n_cpu_moe = layers - layers_on_gpu
    memory = plan_memory(ram_bytes=ram_bytes, model_bytes=size, kv_bytes=ctx * kv_bytes_per_token,
                         os_reserve_bytes=os_reserve_bytes)
    argv = ["-t", str(threads), "-tb", str(threads_batch), "-c", str(ctx), "-ngl", str(n_gpu_layers)]
    if n_cpu_moe is not None:
        argv.extend(["--n-cpu-moe", str(n_cpu_moe)])
    if memory["mlock"]:
        argv.append("--mlock")
    return dict(threads=threads, threads_batch=threads_batch, ctx=ctx, n_gpu_layers=n_gpu_layers,
                n_cpu_moe=n_cpu_moe, mlock=memory["mlock"], warnings=warnings, argv=argv)


def plan_bench(*, model_path: str, threads: int, n_gpu_layers: int = 0, n_cpu_moe: int | None = None,
               prompt_tokens: int = 512, gen_tokens: int = 128, repetitions: int = 3,
               binary: str = "llama-bench") -> list[str]:
    if any(not isinstance(path, str) or not path.strip() or "\x00" in path for path in (binary, model_path)):
        raise PerfError("Нужны путь к модели и имя исполняемого файла llama-bench.")
    _integer("threads", threads, 1)
    _integer("n_gpu_layers", n_gpu_layers)
    _integer("prompt_tokens", prompt_tokens, 1)
    _integer("gen_tokens", gen_tokens, 1)
    _integer("repetitions", repetitions, 1)
    argv = [binary, "-m", model_path, "-t", str(threads), "-ngl", str(n_gpu_layers)]
    if n_cpu_moe is not None:
        argv.extend(["--n-cpu-moe", str(_integer("n_cpu_moe", n_cpu_moe))])
    return argv + ["-p", str(prompt_tokens), "-n", str(gen_tokens), "-r", str(repetitions), "-o", "json"]


def _finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def parse_bench(text: str) -> dict:
    try:
        rows = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        raise PerfError("Неверный JSON бенчмарка.") from None
    if not isinstance(rows, list):
        raise PerfError("JSON бенчмарка должен содержать список измерений.")
    pp, tg = [], []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not {"n_prompt", "n_gen", "avg_ts"} <= row.keys():
            raise PerfError(f"В строке измерения {index} нет обязательных полей.")
        speed = row["avg_ts"]
        if not _finite_number(speed) or speed < 0:
            raise PerfError(f"Неверная скорость в строке измерения {index}.")
        prompt, gen = _integer("n_prompt", row["n_prompt"]), _integer("n_gen", row["n_gen"])
        if gen == 0 and prompt > 0:
            pp.append(speed)
        elif prompt == 0 and gen > 0:
            tg.append(speed)
    return dict(pp_tps=round(mean(pp), 2) if pp else None,
                tg_tps=round(mean(tg), 2) if tg else None, rows=len(rows))


def compare_bench(baseline: dict, current: dict, tolerance: float = 0.05) -> dict:
    if not _finite_number(tolerance) or not 0 <= tolerance < 1:
        raise PerfError("Допуск сравнения должен быть в диапазоне [0, 1).")
    regressions, improvements = [], []
    threshold = Decimal(str(tolerance))
    for metric in _METRICS:
        old, new = baseline.get(metric), current.get(metric)
        if old is None or new is None:
            continue
        if not _finite_number(old) or old <= 0 or not _finite_number(new) or new < 0:
            raise PerfError(f"Некорректные скорости для {metric}: эталон должен быть положительным.")
        # Сравниваем десятичные значения из отчётов без ошибки на границе допуска.
        reference = Decimal(str(old))
        change = (Decimal(str(new)) - reference) / reference
        if change < -threshold or change > threshold:
            result = dict(metric=metric, baseline=old, current=new, change=float(round(change, 4)))
            (regressions if change < -threshold else improvements).append(result)
    return dict(ok=not regressions, regressions=regressions, improvements=improvements)


def _read_bench(path: Path) -> dict:
    return parse_bench(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разбор llama-bench и поиск регрессий")
    commands = parser.add_subparsers(dest="command", required=True)
    parse = commands.add_parser("parse-bench")
    parse.add_argument("--file", type=Path, required=True)
    compare = commands.add_parser("compare")
    compare.add_argument("--baseline", type=Path, required=True)
    compare.add_argument("--current", type=Path, required=True)
    compare.add_argument("--tolerance", type=float, default=0.05)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code
    try:
        if args.command == "parse-bench":
            result = _read_bench(args.file)
            code = 0
        else:
            result = compare_bench(_read_bench(args.baseline), _read_bench(args.current), args.tolerance)
            code = 0 if result["ok"] else 1
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, UnicodeError, PerfError, ArithmeticError, ValueError) as exc:
        print(f"Не удалось обработать бенчмарк: {exc}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())

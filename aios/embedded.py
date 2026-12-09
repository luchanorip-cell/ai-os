"""Модуль встроенного движка llama-server (engine.backend: builtin) для ИИ-ОС."""
from __future__ import annotations

import re
import struct

MODELS_SUBVOL = "@models"
MODELS_MOUNT = "/models"
DEFAULT_BINARY = "/usr/bin/llama-server"

_GIB = 1024 ** 3


class EmbeddedError(Exception):
    """Ошибка планирования или настройки встроенного движка llama.cpp."""


# CG-NSREP v5 (patches/llama.cpp): подкачка MoE-экспертов через page cache.
# Значения по умолчанию — лучший замер на Qwen3-Next-80B-A3B Q4_K_M (20 ГБ RAM).
EXPERT_PAGING_FLAGS = ("--expert-paging-mib", "--expert-prefetch")
EXPERT_PAGING_MAX_MIB = 6144
EXPERT_PAGING_MIN_MIB = 256
_MIB = 1024 ** 2

_GGUF_MAGIC = b"GGUF"
# размеры скалярных типов GGUF: 0 u8,1 i8,2 u16,3 i16,4 u32,5 i32,6 f32,7 bool,10 u64,11 i64,12 f64
_GGUF_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_GGUF_STRING, _GGUF_ARRAY = 8, 9
_MOE_NAME_RE = re.compile(r"(^|[-_.])(a\d+(\.\d+)?[bm]|moe|\d+x\d+(\.\d+)?b)([-_.]|$)", re.IGNORECASE)


def _gguf_kv(path: str, max_kv: int = 4096):
    """Пары (ключ, тип, значение) метаданных GGUF; значение — только у скаляров и строк, массивы пропускаются (None).
    Исключения (OSError, EOFError, ValueError, struct.error) — у вызывающего."""
    with open(path, "rb") as f:
        def rd(fmt: str):
            n = struct.calcsize(fmt)
            b = f.read(n)
            if len(b) != n:
                raise EOFError
            return struct.unpack(fmt, b)[0]

        def rd_str() -> bytes:
            n = rd("<Q")
            if n > 1 << 24:
                raise ValueError("слишком длинная строка")
            b = f.read(n)
            if len(b) != n:
                raise EOFError
            return b

        def skip(vtype: int) -> None:
            if vtype in _GGUF_SCALAR:
                f.seek(struct.calcsize(_GGUF_SCALAR[vtype]), 1)
            elif vtype == _GGUF_STRING:
                f.seek(rd("<Q"), 1)
            elif vtype == _GGUF_ARRAY:
                et, n = rd("<I"), rd("<Q")
                if et in _GGUF_SCALAR:
                    f.seek(struct.calcsize(_GGUF_SCALAR[et]) * n, 1)
                else:
                    for _ in range(n):
                        skip(et)
            else:
                raise ValueError(f"неизвестный тип GGUF {vtype}")

        if f.read(4) != _GGUF_MAGIC:
            return
        if rd("<I") < 2:
            return
        rd("<Q")  # число тензоров
        n_kv = rd("<Q")
        for _ in range(min(n_kv, max_kv)):
            key = rd_str().decode("utf-8", "replace")
            vtype = rd("<I")
            if vtype in _GGUF_SCALAR:
                yield key, vtype, rd(_GGUF_SCALAR[vtype])
            elif vtype == _GGUF_STRING:
                b = rd_str()
                yield key, vtype, b.decode("utf-8", "replace")
            else:
                skip(vtype)
                yield key, vtype, None


def _is_gguf(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == _GGUF_MAGIC
    except OSError:
        return False


def gguf_metadata(path: str, keys_suffixes: tuple[str, ...] | list[str], max_kv: int = 4096) -> dict | None:
    """Скалярные и строковые значения ключей GGUF, оканчивающихся на один из суффиксов (и general.architecture).
    None — не GGUF или ошибка чтения."""
    if not _is_gguf(path):
        return None
    out: dict = {}
    try:
        for key, _vtype, val in _gguf_kv(path, max_kv):
            if val is not None and (key == "general.architecture" or any(key.endswith(s) for s in keys_suffixes)):
                out[key] = val
    except (OSError, EOFError, ValueError, struct.error):
        return None
    return out


def gguf_expert_count(path: str, max_kv: int = 4096) -> int | None:
    """Число экспертов из метаданных GGUF (<arch>.expert_count); 0 — плотная модель; None — не GGUF/ошибка."""
    if not _is_gguf(path):
        return None
    try:
        for key, vtype, val in _gguf_kv(path, max_kv):
            if key.endswith(".expert_count") and vtype in _GGUF_SCALAR and vtype not in (6, 7, 12):
                return int(val)
        return 0
    except (OSError, EOFError, ValueError, struct.error):
        return None


_GEOM_KEYS = (".context_length", ".block_count", ".attention.head_count", ".attention.head_count_kv",
              ".embedding_length", ".attention.key_length", ".attention.value_length")


def model_geometry(path: str) -> dict | None:
    """Геометрия внимания из GGUF: {arch, n_ctx_train, n_layer, n_head_kv, head_dim_k, head_dim_v}; None — нет данных."""
    meta = gguf_metadata(path, _GEOM_KEYS)
    if not meta or not isinstance(meta.get("general.architecture"), str):
        return None
    arch = meta["general.architecture"]

    def g(suffix: str):
        v = meta.get(arch + suffix)
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None

    n_ctx, n_layer, n_head, n_head_kv, n_embd = (g(".context_length"), g(".block_count"), g(".attention.head_count"),
                                                 g(".attention.head_count_kv"), g(".embedding_length"))
    if not (n_ctx and n_layer and n_head and n_embd):
        return None
    dk = g(".attention.key_length") or n_embd // n_head
    dv = g(".attention.value_length") or n_embd // n_head
    return {"arch": arch, "n_ctx_train": n_ctx, "n_layer": n_layer, "n_head_kv": n_head_kv or n_head,
            "head_dim_k": dk, "head_dim_v": dv}


# байт на элемент KV (блочные типы llama.cpp: блок 32 элемента)
KV_TYPE_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 34 / 32, "q5_0": 22 / 32, "q5_1": 24 / 32,
                 "q4_0": 18 / 32, "q4_1": 20 / 32, "iq4_nl": 18 / 32}


def kv_bytes_per_token(geom: dict, type_k: str = "f16", type_v: str = "f16") -> int:
    """Байт KV-кэша на один токен контекста (все слои, K и V)."""
    if type_k not in KV_TYPE_BYTES or type_v not in KV_TYPE_BYTES:
        raise EmbeddedError(f"Неизвестный тип KV-кэша: {type_k}/{type_v}")
    per_layer = geom["n_head_kv"] * (geom["head_dim_k"] * KV_TYPE_BYTES[type_k] + geom["head_dim_v"] * KV_TYPE_BYTES[type_v])
    return int(geom["n_layer"] * per_layer)


LONG_CTX_MIN = 16384  # с этого контекста: flash attention и квантованный KV
_ROPE_FLAGS = ("--rope-scaling", "--rope-scale", "--yarn-orig-ctx", "--rope-freq-scale")
_FA_FLAGS = ("-fa", "--flash-attn")
_KV_FLAGS = ("-ctk", "--cache-type-k", "-ctv", "--cache-type-v")


def _given(user_args: list[str], flags: tuple[str, ...]) -> bool:
    return any(a.split("=", 1)[0] in flags for a in user_args)


def long_context_args(*, geom: dict | None, ctx_size: int, ram_total_bytes: int, model_bytes: int,
                      user_args: list[str]) -> tuple[list[str], str]:
    """Флаги длинного контекста: YaRN сверх обученного контекста, flash attention и квантованный KV-кэш.
    Возвращает (флаги, пояснение для журнала)."""
    if not geom or not ctx_size:
        return [], ""
    out: list[str] = []
    notes: list[str] = []
    n_train = geom["n_ctx_train"]
    if ctx_size > n_train and not _given(user_args, _ROPE_FLAGS):
        scale = ctx_size / n_train
        out += ["--rope-scaling", "yarn", "--rope-scale", f"{scale:g}", "--yarn-orig-ctx", str(n_train)]
        notes.append(f"YaRN x{scale:g} (обучена на {n_train})")
    if ctx_size > LONG_CTX_MIN:
        if not _given(user_args, _FA_FLAGS):
            out += ["-fa", "on"]  # квантованный V-кэш в llama.cpp работает только с flash attention
        if not _given(user_args, _KV_FLAGS):
            reserve = int(1.5 * _GIB)
            t = "q8_0" if model_bytes + kv_bytes_per_token(geom, "q8_0", "q8_0") * ctx_size + reserve <= ram_total_bytes \
                else "q4_0"
            out += ["-ctk", t, "-ctv", t]
            kv = kv_bytes_per_token(geom, t, t) * ctx_size
            notes.append(f"KV {t}: полный контекст {kv / _GIB:.1f} ГиБ")
            need = model_bytes + kv + reserve
            if need > ram_total_bytes:
                notes.append(f"полный контекст не помещается в RAM (нужно {need / _GIB:.1f} ГиБ при "
                             f"{ram_total_bytes / _GIB:.1f} ГиБ): память KV занимается по мере заполнения, сверх RAM — своп")
    return out, "; ".join(notes)


def model_is_moe(path: str) -> bool:
    """MoE-модель: по метаданным GGUF, а если их не прочитать — по имени файла (A3B, MoE, 8x7B)."""
    n = gguf_expert_count(path)
    if n is not None:
        return n > 1
    base = path.replace("\\", "/").rsplit("/", 1)[-1]
    return bool(_MOE_NAME_RE.search(base.rsplit(".", 1)[0]))


def expert_paging_mib(*, ram_total_bytes: int, ram_available_bytes: int | None = None) -> int:
    """Бюджет --expert-paging-mib: до 6144 МиБ, не больше 30 % RAM и половины свободной; 0 — не включать."""
    total = _require_pos_int(ram_total_bytes, "ram_total_bytes", 0)
    limit = total * 0.30
    if ram_available_bytes is not None and ram_available_bytes > 0:
        limit = min(limit, ram_available_bytes * 0.5)
    mib = min(EXPERT_PAGING_MAX_MIB, int(limit // _MIB))
    mib -= mib % EXPERT_PAGING_MIN_MIB
    return mib if mib >= EXPERT_PAGING_MIN_MIB else 0


PREFIX_CACHE_ALIASES = {"--slot-save-path": ("--slot-save-path",),
                        "--ctx-checkpoints": ("--ctx-checkpoints", "-ctxcp", "--swa-checkpoints"),
                        "--cache-ram": ("--cache-ram", "-cram"),
                        "--kv-unified": ("--kv-unified", "-kvu", "--no-kv-unified", "-no-kvu"),
                        "-np": ("-np", "--parallel")}


def prefix_cache_args(*, slot_dir: str, user_args: list[str], checkpoints: int = 4, cache_ram_mib: int = 0,
                      service_slot: bool = True) -> list[str]:
    """Флаги кэша префикса llama-server: слоты на диске, чекпоинты гибридных моделей, RAM-кэш промптов (по умолчанию
    выключен: состояние 8B на ~8K токенов — 1.2 ГиБ, в 1024 МиБ не влезало). service_slot: общий KV двух слотов
    (--kv-unified): слот 0 — чат, слот 1 — служебные запросы (выжимка в простое), которые больше не вытесняют префикс."""
    def given(flag: str) -> bool:
        return any(a == alias or a.startswith(alias + "=") for a in user_args for alias in PREFIX_CACHE_ALIASES[flag])

    out: list[str] = []
    if slot_dir and not given("--slot-save-path"):
        out += ["--slot-save-path", slot_dir]
    if not given("--ctx-checkpoints"):
        out += ["--ctx-checkpoints", str(checkpoints)]
    if not given("--cache-ram"):
        out += ["--cache-ram", str(cache_ram_mib)]
    if service_slot and not given("--kv-unified") and not given("-np"):
        out += ["--kv-unified"]
    return out


def expert_paging_args(*, is_moe: bool, ram_total_bytes: int, ram_available_bytes: int | None = None,
                       user_args: list[str] | None = None) -> list[str]:
    """Флаги CG-NSREP v5 по умолчанию для MoE: --expert-prefetch off --expert-paging-mib N.

    Для плотных моделей, при нехватке RAM или если флаги уже заданы вручную — пусто.
    """
    if not is_moe:
        return []
    if any(a.split("=", 1)[0] in EXPERT_PAGING_FLAGS for a in (user_args or [])):
        return []
    mib = expert_paging_mib(ram_total_bytes=ram_total_bytes, ram_available_bytes=ram_available_bytes)
    if not mib:
        return []
    return ["--expert-prefetch", "off", "--expert-paging-mib", str(mib)]


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EmbeddedError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def _require_pos_int(value: int, name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise EmbeddedError(f"Параметр {name} должен быть целым числом >= {minimum}")
    return value


def plan_build_llama(*, src: str, prefix: str, jobs: int = 4) -> list[list[str]]:
    src_clean = _require_non_empty(src, "src").rstrip("/") or "/"
    prefix_clean = _require_non_empty(prefix, "prefix").rstrip("/") or "/"
    jobs_val = _require_pos_int(jobs, "jobs", 1)

    build_dir = f"{src_clean}/build"
    return [
        [
            "cmake",
            "-S",
            src_clean,
            "-B",
            build_dir,
            f"-DCMAKE_INSTALL_PREFIX={prefix_clean}",
            "-DGGML_AVX2=ON",
            "-DGGML_CUDA=OFF",
            "-DGGML_VULKAN=OFF",
            "-DGGML_METAL=OFF",
            "-DBUILD_SHARED_LIBS=OFF",
        ],
        [
            "cmake",
            "--build",
            build_dir,
            "--target",
            "llama-server",
            "-j",
            str(jobs_val),
        ],
        [
            "cmake",
            "--install",
            build_dir,
            "--prefix",
            prefix_clean,
        ],
    ]


def plan_install_into_initramfs(*, prefix: str, staging_dir: str) -> list[list[str]]:
    prefix_clean = _require_non_empty(prefix, "prefix").rstrip("/") or "/"
    staging_clean = _require_non_empty(staging_dir, "staging_dir").rstrip("/") or "/"
    target_dir = f"{staging_clean}/usr/bin"
    target_bin = f"{target_dir}/llama-server"
    source_bin = f"{prefix_clean}/bin/llama-server"
    return [
        ["mkdir", "-p", target_dir],
        ["cp", "-f", source_bin, target_bin],
        ["chmod", "0755", target_bin],
    ]


def tune_engine(*, ram_bytes: int, cpu_count: int, disk_free_bytes: int) -> dict:
    ram = _require_pos_int(ram_bytes, "ram_bytes", 0)
    disk = _require_pos_int(disk_free_bytes, "disk_free_bytes", 0)
    cpus = _require_pos_int(cpu_count, "cpu_count", 1)

    if ram < 4 * _GIB:
        ctx_size = 2048
        cpu_moe = True
        n_cpu_moe = None
        reason = (
            f"Мало ОЗУ ({ram / _GIB:.1f} ГиБ < 4 ГиБ): выбран минимальный контекст 2048 "
            "и полный оффлоад MoE-экспертов (--cpu-moe) при потоках по числу CPU."
        )
    elif ram < 12 * _GIB:
        ctx_size = 4096
        cpu_moe = False
        n_cpu_moe = 32
        reason = (
            f"Средний объём ОЗУ ({ram / _GIB:.1f} ГиБ, 4..12 ГиБ): контекст 4096 "
            "и частичный оффлоад 32 слоёв MoE на CPU; свободного места на диске "
            f"{disk / _GIB:.1f} ГиБ."
        )
    else:
        ctx_size = 8192
        cpu_moe = False
        n_cpu_moe = 8
        reason = (
            f"Достаточно ОЗУ ({ram / _GIB:.1f} ГиБ >= 12 ГиБ): расширенный контекст 8192 "
            "и оффлоад только 8 слоёв MoE на CPU для максимальной скорости."
        )

    return {
        "n_gpu_layers": 0,
        "threads": cpus,
        "ctx_size": ctx_size,
        "n_cpu_moe": n_cpu_moe,
        "cpu_moe": cpu_moe,
        "reason": reason,
    }


def weights_status(*, model_path: str, exists: bool, size_bytes: int | None) -> dict:
    path = _require_non_empty(model_path, "model_path")
    if not exists:
        return {
            "ok": False,
            "code": "missing",
            "message": f"Отсутствуют веса модели по пути {path}. Установите GGUF в {MODELS_MOUNT}.",
        }
    if size_bytes is None or isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes < 1:
        return {
            "ok": False,
            "code": "empty",
            "message": f"Файл весов {path} пустой или недокачан.",
        }
    return {
        "ok": True,
        "code": "ok",
        "message": f"Веса модели найдены: {path} ({size_bytes} байт).",
    }


def build_builtin_argv(
    *,
    binary: str,
    model_path: str,
    host: str = "127.0.0.1",
    port: int = 8080,
    threads: int,
    ctx_size: int,
    n_cpu_moe: int | None = None,
    cpu_moe: bool = False,
    extra_args: list[str] | None = None,
) -> list[str]:
    bin_clean = _require_non_empty(binary, "binary")
    model_clean = _require_non_empty(model_path, "model_path")
    host_clean = _require_non_empty(host, "host")
    port_val = _require_pos_int(port, "port", 1)
    if port_val > 65535:
        raise EmbeddedError("Порт должен быть в диапазоне 1..65535")
    threads_val = _require_pos_int(threads, "threads", 1)
    ctx_val = _require_pos_int(ctx_size, "ctx_size", 1)

    argv = [
        bin_clean,
        "-m",
        model_clean,
        "--host",
        host_clean,
        "--port",
        str(port_val),
        "-ngl",
        "0",
        "-c",
        str(ctx_val),
        "--threads",
        str(threads_val),
    ]
    if n_cpu_moe is not None:
        moe_val = _require_pos_int(n_cpu_moe, "n_cpu_moe", 0)
        argv.extend(["--n-cpu-moe", str(moe_val)])
    if cpu_moe:
        argv.append("--cpu-moe")
    if extra_args:
        for item in extra_args:
            if item == "--no-mmap":
                raise EmbeddedError("Отключение mmap (--no-mmap) запрещено для встроенного движка")
            argv.append(item)
    return argv


def engine_status(*, weights: dict, health: dict | None) -> dict:
    if not isinstance(weights, dict):
        raise EmbeddedError("weights должен быть словарём")
    if not weights.get("ok"):
        return {
            "ok": False,
            "code": str(weights.get("code") or "missing"),
            "message": str(weights.get("message") or "Веса модели недоступны."),
        }
    if health is None:
        return {
            "ok": False,
            "code": "no_health",
            "message": "Состояние healthcheck встроенного движка пока неизвестно.",
        }
    if not isinstance(health, dict):
        raise EmbeddedError("health должен быть словарём или None")
    if health.get("ok"):
        return {
            "ok": True,
            "code": "ok",
            "message": "Встроенный движок llama-server готов к работе.",
        }
    status = str(health.get("status") or "unhealthy")
    return {
        "ok": False,
        "code": status,
        "message": f"Встроенный движок не прошёл проверку состояния: {status}.",
    }


def render_builtin_yaml(*, model_file: str, models_dir: str = "/models") -> str:
    mfile = _require_non_empty(model_file, "model_file")
    mdir = _require_non_empty(models_dir, "models_dir")
    return (
        "engine:\n"
        "  backend: builtin\n"
        f"  models_dir: {mdir}\n"
        f"  model_file: {mfile}\n"
        "  host: 127.0.0.1\n"
        "  port: 8080\n"
    )

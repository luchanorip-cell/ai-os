"""Модуль установки и подготовки весов модели GGUF на диск данных (@models)."""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import shlex

MODELS_SUBVOL = "@models"
MODELS_MOUNT = "/models"
HF_REPO = "Qwen/Qwen3-Next-80B-A3B-Instruct-GGUF"
DEFAULT_QUANT = "Q4_K_M"
BACKUP_MODEL_ID = "Qwen3-0.6B-Q8_0"
OFFICIAL_GGUF_BYTES = {
    "Q4_K_M": 48410988384,
    "Q5_0": 54994915168,
    "Q5_K_M": 56710369120,
    "Q6_K": 65528461152,
    "Q8_0": 84812052320,
    "F16": 159458212512,
}

_GIB = 1024 ** 3
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


class ProvisionError(Exception):
    """Ошибка подготовки, проверки или планирования установки модели."""


def _require_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProvisionError(f"Параметр {name} не должен быть пустым")
    return value.strip()


def _require_int(value: int, name: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ProvisionError(f"Параметр {name} должен быть целым числом >= {minimum}")
    return value


def gguf_filename(quant: str) -> str:
    if not isinstance(quant, str) or quant not in OFFICIAL_GGUF_BYTES or quant == "F16":
        raise ProvisionError(f"Неподдерживаемый квант: {quant!r}")
    return f"Qwen3-Next-80B-A3B-Instruct-{quant}.gguf"


def hf_url(quant: str) -> str:
    filename = gguf_filename(quant)
    return f"https://huggingface.co/{HF_REPO}/resolve/main/{filename}"


def recommend_install(*, ram_bytes: int, disk_free_bytes: int) -> dict:
    ram = _require_int(ram_bytes, "ram_bytes", 0)
    disk = _require_int(disk_free_bytes, "disk_free_bytes", 0)

    min_size = OFFICIAL_GGUF_BYTES[DEFAULT_QUANT]
    if disk < min_size:
        return {
            "mode": "backup",
            "quant": BACKUP_MODEL_ID,
            "bytes": 0,
            "reason": (
                f"Свободного места на диске ({disk / _GIB:.1f} ГиБ) недостаточно для {DEFAULT_QUANT} "
                f"({min_size / _GIB:.1f} ГиБ): выбрана резервная компактная модель {BACKUP_MODEL_ID}."
            ),
        }

    if ram < 4 * _GIB:
        return {
            "mode": "full",
            "quant": DEFAULT_QUANT,
            "bytes": min_size,
            "reason": (
                f"ОЗУ меньше 4 ГиБ ({ram / _GIB:.1f} ГиБ): рекомендуется базовый квант {DEFAULT_QUANT}."
            ),
        }

    candidates = [
        (q, sz)
        for q, sz in OFFICIAL_GGUF_BYTES.items()
        if q != "F16" and disk >= sz
    ]
    best_quant, best_size = max(candidates, key=lambda item: item[1])
    return {
        "mode": "full",
        "quant": best_quant,
        "bytes": best_size,
        "reason": (
            f"На диске свободно {disk / _GIB:.1f} ГиБ, ОЗУ {ram / _GIB:.1f} ГиБ: "
            f"выбран максимальный помещающийся квант {best_quant}."
        ),
    }


def check_space(*, need_bytes: int, free_bytes: int) -> dict:
    need = _require_int(need_bytes, "need_bytes", 0)
    free = _require_int(free_bytes, "free_bytes", 0)
    if free >= need:
        return {
            "ok": True,
            "reason": f"Свободного места достаточно: требуется {need} байт, доступно {free} байт.",
        }
    return {
        "ok": False,
        "reason": f"Нехватка места на диске: требуется {need} байт, доступно {free} байт.",
    }


def sha256_hex(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray)):
        raise ProvisionError("Ожидаются байты для вычисления SHA-256")
    return hashlib.sha256(data).hexdigest()


def verify_sha256(digest: str, expected: str) -> bool:
    for name, val in (("digest", digest), ("expected", expected)):
        if (
            not isinstance(val, str)
            or len(val) != 64
            or any(ch not in _HEX_CHARS for ch in val)
        ):
            raise ProvisionError(f"Параметр {name} должен быть 64-символьной hex-строкой SHA-256")
    return hmac.compare_digest(digest.lower(), expected.lower())


def plan_download(*, dest_dir: str, quant: str, resume: bool = True) -> list[list[str]]:
    dest = _require_non_empty(dest_dir, "dest_dir").rstrip("/") or "/"
    url = hf_url(quant)
    filename = gguf_filename(quant)
    target = f"{dest}/{filename}" if dest != "/" else f"/{filename}"
    curl_cmd = ["curl", "-fL"]
    if resume:
        curl_cmd.extend(["-C", "-"])
    curl_cmd.extend(["-o", target, url])
    return [
        ["mkdir", "-p", dest],
        curl_cmd,
    ]


def plan_import(*, source: str, dest_dir: str) -> list[list[str]]:
    src = _require_non_empty(source, "source")
    dest = _require_non_empty(dest_dir, "dest_dir").rstrip("/") or "/"
    fname = os.path.basename(src.rstrip("/")) or "model.gguf"
    target = f"{dest}/{fname}" if dest != "/" else f"/{fname}"
    return [
        ["mkdir", "-p", dest],
        ["cp", "-f", src, target],
    ]


def plan_models_subvol(*, top: str) -> list[list[str]]:
    top_clean = _require_non_empty(top, "top").rstrip("/")
    subvol_path = f"{top_clean}/{MODELS_SUBVOL}" if top_clean else f"/{MODELS_SUBVOL}"
    return [
        ["btrfs", "subvolume", "create", subvol_path],
        ["mkdir", "-p", MODELS_MOUNT],
        ["mount", "-o", f"subvol={MODELS_SUBVOL}", "DEVICE", MODELS_MOUNT],
    ]


def parse_install_command(line: str) -> dict:
    if not isinstance(line, str) or not line.strip():
        raise ProvisionError("Пустая команда установки модели")
    try:
        tokens = shlex.split(line.strip())
    except ValueError as exc:
        raise ProvisionError(f"Некорректный синтаксис команды: {exc}") from exc

    if len(tokens) < 2:
        raise ProvisionError("Неизвестная команда установки модели")

    head = (tokens[0], tokens[1])
    if head not in {("/model", "install"), ("/модель", "установить")}:
        raise ProvisionError("Неизвестная команда установки модели")

    rest = tokens[2:]
    if not rest:
        return {"action": "install", "quant": DEFAULT_QUANT, "source": None}
    if len(rest) == 1:
        gguf_filename(rest[0])
        return {"action": "install", "quant": rest[0], "source": None}
    if len(rest) == 2 and rest[0] == "--from" and rest[1].strip():
        return {"action": "install", "quant": None, "source": rest[1]}
    raise ProvisionError("Некорректные аргументы команды установки модели")


def plan_full_image(*, include_weights: bool, quant: str, size_gb: int) -> dict:
    gguf_filename(quant)
    size = _require_int(size_gb, "size_gb", 1)

    if include_weights:
        min_size_gb = math.ceil((OFFICIAL_GGUF_BYTES[quant] + 2 * _GIB) / _GIB)
        if size < min_size_gb:
            raise ProvisionError(
                f"Размер образа {size} ГиБ меньше минимального {min_size_gb} ГиБ для кванта {quant}"
            )
        steps = [
            *plan_models_subvol(top="/aios-top"),
            *plan_download(dest_dir=MODELS_MOUNT, quant=quant, resume=True),
        ]
    else:
        min_size_gb = 8
        steps = []

    return {
        "include_weights": bool(include_weights),
        "quant": quant,
        "size_gb": size,
        "min_size_gb": min_size_gb,
        "steps": steps,
    }

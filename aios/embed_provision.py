"""
e5-small в установщике ИИ-ОС: копирование с ISO или докачка, проверка sha256,
конфиг памяти. Только стандартная библиотека.
"""

import copy
import hashlib
import os
import re

EMBED_FILE = "multilingual-e5-small-Q8_0.gguf"
EMBED_SHA256 = "e011debc1208e31bf7b6aebee2d9fc8bd2ca11694a77ed66ac9d0c9d0a877c93"
EMBED_SIZE = 138_000_000
ISO_PATH = "models/embed/" + EMBED_FILE
MARGIN = 512 * 1024 * 1024
MIB = 1024 * 1024


class ProvisionError(Exception):
    pass


def provision_plan(iso_files: dict[str, int], *, free_bytes: int,
                   online: bool, existing_ok: bool = False) -> dict:
    if free_bytes < 0:
        raise ProvisionError("free_bytes must be >= 0")

    if existing_ok:
        return {"action": "skip", "reason": "уже установлена"}

    if ISO_PATH in iso_files:
        file_size = iso_files[ISO_PATH]
        if free_bytes >= file_size + MARGIN:
            return {"action": "copy", "reason": "с ISO"}
        else:
            return {"action": "skip", "reason": "мало места"}

    if not online:
        return {"action": "skip", "reason": "нет сети и модели на ISO"}

    if free_bytes < EMBED_SIZE + MARGIN:
        return {"action": "skip", "reason": "мало места"}

    return {"action": "download", "reason": "из сети"}


def sha256_file(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


def verify_file(path: str, expected: str = EMBED_SHA256) -> bool:
    try:
        actual = sha256_file(path)
        return actual.lower() == expected.lower()
    except (OSError, IOError):
        return False


def resume_headers(partial_size: int) -> dict:
    if partial_size < 0:
        raise ProvisionError("partial_size must be >= 0")
    if partial_size == 0:
        return {}
    return {"Range": f"bytes={partial_size}-"}


def parse_content_range(value: str) -> tuple[int, int, int]:
    value = value.strip()
    # Match: bytes <start>-<end>/<total>
    m = re.match(r"(?i)^bytes\s+(\d+)-(\d+)/(\d+)$", value)
    if not m:
        raise ProvisionError(f"invalid Content-Range: {value}")
    start = int(m.group(1))
    end = int(m.group(2))
    total = int(m.group(3))
    if not (0 <= start <= end < total):
        raise ProvisionError(f"invalid range values: {start}-{end}/{total}")
    return (start, end, total)


def attempt_order(urls: list[str], attempts: int = 3) -> list[tuple[str, int]]:
    if not urls:
        raise ProvisionError("urls must not be empty")
    if attempts < 1:
        raise ProvisionError("attempts must be >= 1")
    if len(urls) != len(set(urls)):
        raise ProvisionError("duplicate URLs")
    for url in urls:
        if not url.startswith("https://"):
            raise ProvisionError(f"URL must be https: {url}")

    result = []
    for attempt in range(1, attempts + 1):
        for url in urls:
            result.append((url, attempt))
    return result


def config_patch(cfg: dict, model_path: str) -> dict:
    if not model_path.startswith("/"):
        raise ProvisionError("model_path must be absolute")
    if not model_path.endswith(".gguf"):
        raise ProvisionError("model_path must end with .gguf")

    result = copy.deepcopy(cfg)
    if "memory" not in result:
        result["memory"] = {}
    result["memory"]["embeddings"] = True
    result["memory"]["embed_model"] = model_path
    if "embed_port" not in result["memory"]:
        result["memory"]["embed_port"] = 8091
    return result


def progress_text(done: int, total: int, lang: str = "ru") -> str:
    if lang not in ("ru", "en"):
        raise ProvisionError(f"unsupported lang: {lang}")

    done_mb = done // MIB
    if total > 0:
        total_mb = total // MIB
        p = min(100, done * 100 // total)
        if lang == "ru":
            return f"Модель памяти: {p}% ({done_mb} из {total_mb} МБ)"
        else:
            return f"Memory model: {p}% ({done_mb} of {total_mb} MB)"
    else:
        if lang == "ru":
            return f"Модель памяти: {done_mb} МБ"
        else:
            return f"Memory model: {done_mb} MB"

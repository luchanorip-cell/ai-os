"""
Векторный индекс памяти ИИ-ОС: sqlite-vec, int8-квантование, запасной поиск.
Только стандартная библиотека.
"""

import math
import re
import struct

DIM = 384
VEC_EXT_MIN_ITEMS = 5000
VEC_EXT_MIN_SQLITE = (3, 41, 0)


class MemVecError(Exception):
    pass


def l2_normalize(vec: list[float]) -> list[float]:
    if not vec:
        raise MemVecError("empty vector")
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        raise MemVecError("zero vector")
    return [x / norm for x in vec]


def pack_f32(vec: list[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_f32(blob: bytes) -> list[float]:
    if len(blob) % 4 != 0:
        raise MemVecError("blob length not multiple of 4")
    n = len(blob) // 4
    return list(struct.unpack(f"<{n}f", blob))


def quantize_int8(vec: list[float]) -> tuple[bytes, float]:
    max_abs = max(abs(x) for x in vec) if vec else 0.0
    if max_abs == 0:
        return b"\x00" * len(vec), 0.0
    scale = max_abs / 127
    quantized = []
    for x in vec:
        q = round(x / scale)
        q = max(-127, min(127, q))
        quantized.append(q)
    blob = struct.pack(f"<{len(vec)}b", *quantized)
    return blob, scale


def dequantize_int8(blob: bytes, scale: float) -> list[float]:
    n = len(blob)
    values = struct.unpack(f"<{n}b", blob)
    return [q * scale for q in values]


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise MemVecError("different lengths")
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class VectorIndex:
    def __init__(self, dim: int = DIM, *, quantized: bool = False):
        self._dim = dim
        self._quantized = quantized
        self._data: dict[int, tuple] = {}  # id -> (vec, scale) or (vec,)

    def add(self, item_id: int, vec: list[float]) -> None:
        if len(vec) != self._dim:
            raise MemVecError(f"expected dim {self._dim}, got {len(vec)}")
        normed = l2_normalize(vec)
        if self._quantized:
            blob, scale = quantize_int8(normed)
            self._data[item_id] = (blob, scale)
        else:
            self._data[item_id] = (normed,)

    def remove(self, item_id: int) -> bool:
        if item_id in self._data:
            del self._data[item_id]
            return True
        return False

    def search(self, query: list[float], k: int = 5, *, min_cos: float = 0.0) -> list[tuple[int, float]]:
        if k < 1:
            raise MemVecError("k must be >= 1")
        if len(query) != self._dim:
            raise MemVecError(f"expected dim {self._dim}, got {len(query)}")
        if not self._data:
            return []

        query_normed = l2_normalize(query)
        results = []
        for item_id, stored in self._data.items():
            if self._quantized:
                blob, scale = stored
                stored_vec = dequantize_int8(blob, scale)
            else:
                stored_vec = stored[0]
            sim = cosine(query_normed, stored_vec)
            sim_rounded = round(sim, 4)
            if sim_rounded >= min_cos:
                results.append((item_id, sim_rounded))

        results.sort(key=lambda x: (-x[1], x[0]))
        return results[:k]

    def __len__(self) -> int:
        return len(self._data)


def should_use_vec_ext(sqlite_version: str, ext_available: bool, n_items: int) -> bool:
    if not ext_available:
        return False
    if n_items < VEC_EXT_MIN_ITEMS:
        return False

    parts = sqlite_version.split(".")
    try:
        version = tuple(int(p) for p in parts)
    except ValueError:
        return False

    # Compare with VEC_EXT_MIN_SQLITE
    for i in range(len(VEC_EXT_MIN_SQLITE)):
        if i >= len(version):
            return False
        if version[i] < VEC_EXT_MIN_SQLITE[i]:
            return False
        if version[i] > VEC_EXT_MIN_SQLITE[i]:
            return True
    return True


def vec0_schema(dim: int = DIM, *, table: str = "memory_vec", int8: bool = False) -> str:
    if not re.match(r"^[a-z_][a-z0-9_]*$", table):
        raise MemVecError(f"invalid table name: {table}")
    if dim < 1 or dim > 4096:
        raise MemVecError(f"dim must be 1..4096, got {dim}")
    dtype = "int8" if int8 else "float"
    return f"CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING vec0(embedding {dtype}[{dim}])"


def migration_plan(rows: list[tuple[int, bytes | None]], dim: int = DIM) -> dict:
    to_embed = []
    ok = []
    bad = []
    expected_size = dim * 4

    for row_id, blob in rows:
        if blob is None:
            to_embed.append(row_id)
        elif len(blob) == expected_size:
            ok.append(row_id)
        else:
            bad.append(row_id)

    return {
        "to_embed": sorted(to_embed),
        "ok": sorted(ok),
        "bad": sorted(bad),
    }

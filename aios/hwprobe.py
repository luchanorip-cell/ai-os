"""Оценка вместимости официальных GGUF-файлов Qwen3-Next."""

from __future__ import annotations

import re


OFFICIAL_GGUF_BYTES: dict[str, int] = {
    "Q4_K_M": 48410988384,
    "Q5_0": 54994915168,
    "Q5_K_M": 56710369120,
    "Q6_K": 65528461152,
    "Q8_0": 84812052320,
    "F16": 159458212512,
}


def parse_memtotal_bytes(meminfo_text: str) -> int:
    """Извлечь MemTotal из формата /proc/meminfo и перевести кБ в байты."""
    if not isinstance(meminfo_text, str):
        raise ValueError("Текст meminfo должен быть строкой")
    for line in meminfo_text.splitlines():
        if re.match(r"^\s*MemTotal\s*:", line):
            match = re.fullmatch(r"\s*MemTotal\s*:\s*([0-9]+)\s+kB\s*", line)
            if not match:
                raise ValueError("Некорректное значение MemTotal")
            return int(match.group(1)) * 1024
    raise ValueError("В meminfo отсутствует MemTotal")


def _nonnegative_integer(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} должен быть неотрицательным целым числом")
    return value


def recommend_quants(ram_bytes: int, vram_bytes: int, disk_bytes: int) -> list[dict]:
    """Вернуть размеры моделей и два независимых признака вместимости."""
    ram_bytes = _nonnegative_integer(ram_bytes, "ram_bytes")
    vram_bytes = _nonnegative_integer(vram_bytes, "vram_bytes")
    disk_bytes = _nonnegative_integer(disk_bytes, "disk_bytes")
    return [
        {
            "quant": quant,
            "bytes": size,
            "fits_file_on_disk": disk_bytes >= size,
            "fits_weights_in_memory": ram_bytes + vram_bytes >= size,
        }
        for quant, size in sorted(OFFICIAL_GGUF_BYTES.items(), key=lambda item: (item[1], item[0]))
    ]


def format_report(
    rows: list[dict], *, ram_bytes: int, vram_bytes: int, disk_bytes: int
) -> str:
    """Сформировать пояснение без предположений о запасе памяти."""
    _nonnegative_integer(ram_bytes, "ram_bytes")
    _nonnegative_integer(vram_bytes, "vram_bytes")
    _nonnegative_integer(disk_bytes, "disk_bytes")
    lines = [
        "Оценка размещения официальных весов Qwen3-Next-80B-A3B-Instruct.",
        f"Доступно по входным данным: RAM {ram_bytes} байт, VRAM {vram_bytes} байт, диск {disk_bytes} байт.",
        "Для каждого варианта отдельно проверены размер файла на диске и размер весов в сумме RAM + VRAM.",
    ]
    for row in rows:
        quant = row.get("quant", "неизвестный квант")
        size = row.get("bytes", "неизвестный размер")
        disk = "помещается" if row.get("fits_file_on_disk") else "не помещается"
        memory = "помещаются" if row.get("fits_weights_in_memory") else "не помещаются"
        lines.append(f"{quant}: файл {size} байт — {disk} на диске; веса {memory} в RAM + VRAM.")
    lines.append(
        "Ограничение: проверяется только размер файла и самих весов. Операционная система (ОС), "
        "KV-кэш, контекст и буферы движка не учтены; дополнительный запас не вычислялся."
    )
    return "\n".join(lines)

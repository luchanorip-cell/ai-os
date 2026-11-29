import pytest

from aios.hwprobe import OFFICIAL_GGUF_BYTES, format_report, parse_memtotal_bytes, recommend_quants

EXPECTED = {
    "Q4_K_M": 48410988384,
    "Q5_0": 54994915168,
    "Q5_K_M": 56710369120,
    "Q6_K": 65528461152,
    "Q8_0": 84812052320,
    "F16": 159458212512,
}


def test_official_bytes_exact() -> None:
    assert OFFICIAL_GGUF_BYTES == EXPECTED


def test_parse_memtotal() -> None:
    text = "MemTotal:       32789428 kB\nMemFree:        1000 kB\n"
    assert parse_memtotal_bytes(text) == 32789428 * 1024


def test_parse_memtotal_missing() -> None:
    with pytest.raises(ValueError):
        parse_memtotal_bytes("MemFree: 1 kB\n")


def test_recommend_order_and_flags() -> None:
    ram = 64 * 10**9
    vram = 8 * 10**9
    disk = 70 * 10**9
    rows = recommend_quants(ram, vram, disk)
    assert [r["quant"] for r in rows] == ["Q4_K_M", "Q5_0", "Q5_K_M", "Q6_K", "Q8_0", "F16"]
    by = {r["quant"]: r for r in rows}
    assert by["Q4_K_M"]["fits_weights_in_memory"] is True  # 72e9 > 48.4e9
    assert by["Q4_K_M"]["fits_file_on_disk"] is True
    assert by["Q8_0"]["fits_weights_in_memory"] is False  # 72e9 < 84.8e9
    assert by["Q8_0"]["fits_file_on_disk"] is False
    assert by["Q6_K"]["fits_file_on_disk"] is True  # 70e9 > 65.5e9
    assert by["F16"]["fits_file_on_disk"] is False
    for r in rows:
        assert r["bytes"] == EXPECTED[r["quant"]]


def test_exact_boundary() -> None:
    n = EXPECTED["Q4_K_M"]
    rows = recommend_quants(n, 0, n)
    q4 = next(r for r in rows if r["quant"] == "Q4_K_M")
    assert q4["fits_weights_in_memory"] is True
    assert q4["fits_file_on_disk"] is True
    rows = recommend_quants(n - 1, 0, n - 1)
    q4 = next(r for r in rows if r["quant"] == "Q4_K_M")
    assert q4["fits_weights_in_memory"] is False
    assert q4["fits_file_on_disk"] is False


def test_negative_rejected() -> None:
    with pytest.raises(ValueError):
        recommend_quants(-1, 0, 10)


def test_report_mentions_limits() -> None:
    rows = recommend_quants(32 * 10**9, 0, 50 * 10**9)
    text = format_report(rows, ram_bytes=32 * 10**9, vram_bytes=0, disk_bytes=50 * 10**9)
    assert len(text) >= 200
    for name in EXPECTED:
        assert name in text
    low = text.lower()
    assert "кэш" in low or "kv" in low
    assert "ос" in low or "система" in low

"""Кодовое слово владельца (aios.owner): проверка по scrypt-хешу, блокировка перебора, сеанс, вырезание слова.

Настоящее слово тесты не знают и не ищут: используется отдельный тестовый хеш (подмена пути), переменная окружения
AIOS_OWNER_WORD не используется.
"""
import base64
import hashlib
import json
import pathlib

import pytest

from aios import owner as O

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST_WORD = "тестовое-слово-42"


def make_hash(path, word=TEST_WORD, n=2 ** 10):
    salt = b"0123456789abcdef"
    h = hashlib.scrypt(word.encode(), salt=salt, n=n, r=8, p=1, dklen=32)
    path.write_text(json.dumps({"alg": "scrypt", "n": n, "r": 8, "p": 1, "salt": base64.b64encode(salt).decode(),
                                "hash": base64.b64encode(h).decode()}))
    return str(path)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_repo_hash_file_shape():
    """В репозитории — только хеш: scrypt n=2^17 r=8 p=1, dklen 32, соль base64; самого слова нет."""
    d = json.loads((ROOT / "aios/etc/owner_word.json").read_text())
    assert d["alg"] == "scrypt" and (d["n"], d["r"], d["p"]) == (2 ** 17, 8, 1)
    assert len(base64.b64decode(d["hash"])) == 32 and len(base64.b64decode(d["salt"])) >= 16
    assert O.load_params(str(ROOT / "aios/etc/owner_word.json"))["dklen"] == 32
    assert O.WORD_PATH.endswith("aios/etc/owner_word.json")


def test_real_hash_rejects_wrong_word(tmp_path):
    """Негативная проверка с настоящим хешем: заведомо неверное слово отклоняется (n=2^17 — память 128 МБ)."""
    a = O.OwnerAuth(state_path=None)
    assert a.configured()
    r = a.verify("заведомо-неверное-слово")
    assert r == {"ok": False, "reason": "wrong", "wait": 2} and not a.active()


def test_verify_strip_session_timeout(tmp_path):
    c = Clock()
    a = O.OwnerAuth(make_hash(tmp_path / "w.json"), str(tmp_path / "st.json"), session_s=600, clock=c)
    assert a.verify(f"  {TEST_WORD}\n")["ok"] and a.active() and a.remaining_s() == 600
    c.t += 599
    assert a.active()
    c.t += 2
    assert not a.active()
    a.verify(TEST_WORD)
    a.end()
    assert not a.active()


def test_backoff_and_lock(tmp_path):
    c = Clock()
    st = tmp_path / "st.json"
    a = O.OwnerAuth(make_hash(tmp_path / "w.json"), str(st), clock=c)
    assert a.verify("нет")["wait"] == 2
    r = a.verify(TEST_WORD)  # во время паузы даже верное слово не проверяется
    assert r["reason"] == "wait" and not r["ok"] and not a.active()
    for i in range(2, 5):
        c.t += 100
        assert a.verify(f"нет{i}")["reason"] == "wrong"
    c.t += 100
    r = a.verify("нет5")  # пятая неудача подряд — блокировка
    assert r["reason"] == "wrong" and r["wait"] >= O.LOCK_S - 1
    c.t += 100
    assert a.verify(TEST_WORD)["reason"] == "locked"
    # блокировка переживает перезапуск; в файле состояния нет ни слова, ни хеша
    b = O.OwnerAuth(make_hash(tmp_path / "w.json"), str(st), clock=c)
    assert b.verify(TEST_WORD)["reason"] == "locked"
    assert TEST_WORD not in st.read_text() and "hash" not in st.read_text()
    c.t += O.LOCK_S
    assert b.verify(TEST_WORD)["ok"]
    assert json.loads(st.read_text())["fails"] == 0


def test_intake_scrubs_word(tmp_path):
    a = O.OwnerAuth(make_hash(tmp_path / "w.json"), None, clock=Clock())
    r = a.intake(f"/owner {TEST_WORD} установи htop", human=True)
    assert r["result"]["ok"] and r["text"] == f"{O.MARKER} установи htop" and TEST_WORD not in json.dumps(r)
    r = a.intake("владелец: неверное сделай что-то", human=True)
    assert not r["result"]["ok"] and r["text"].startswith(O.REJECTED) and "неверное" not in r["text"]
    a.end()
    # не человек (очередь от модели, служебный канал): слово не проверяется, но вырезается
    r = a.intake(f"/владелец {TEST_WORD}", human=False)
    assert r["result"]["reason"] == "not_human" and not a.active() and TEST_WORD not in r["text"]
    assert a.intake("привет", human=True) == {"text": "привет", "attempt": False, "result": None, "rest": ""}
    assert O.parse("/owner off") is None and O.parse("/owner status") is None


def test_scrub_anywhere():
    t = f"вывод: ... /owner {TEST_WORD} ... Владелец: {TEST_WORD}x"
    s = O.scrub(t)
    assert TEST_WORD not in s and s.count(O.MARKER) == 2
    assert O.scrub("/owner off") == "/owner off"

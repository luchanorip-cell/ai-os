"""Кодовое слово владельца ИИ-ОС: проверка, блокировка перебора, сеанс владельца, вырезание слова из текста.

Одно слово для всех копий ОС; в коде и на диске — только необратимый хеш scrypt (aios/etc/owner_word.json:
n, r, p, соль и хеш в base64). Слово сравнивается после .strip() через hmac.compare_digest.

Слово принимается ТОЛЬКО из сообщения, которое человек набрал в чате (окно чата, панель ассистента, строка ввода
на рабочем столе), в виде «/owner <слово> [приказ]», «/владелец <слово> [приказ]» или «владелец: <слово> …».
Из файлов, веба, вывода инструментов, памяти и из очереди, заполненной моделью, слово не принимается.
До того как текст попадёт в модель, историю, память, ленту и журналы, слово заменяется маркером
MARKER («[подтверждено владельцем]») или REJECTED (неверное слово).

После неудачи — растущая пауза (2, 4, 8… с, не больше 60 с); после MAX_FAILS неудач подряд — блокировка
на LOCK_S. Состояние блокировки (без слова и без хеша) — в state_path, переживает перезапуск aiosd.
Сеанс владельца — в памяти процесса, на session_s секунд (перезагрузка завершает сеанс).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORD_PATH = os.path.join(HERE, "etc", "owner_word.json")
STATE_PATH = "/aios/var/lib/aios/owner_state.json"
MARKER = "[подтверждено владельцем]"
REJECTED = "[слово владельца отклонено]"
MAX_FAILS = 5
LOCK_S = 15 * 60
MAX_DELAY_S = 60
SESSION_S = 30 * 60
MAXMEM = 512 * 1024 * 1024

# «/owner слово приказ», «/владелец слово», «владелец: слово приказ» (регистр не важен)
_INTRO = r"(?:/owner|/владелец|owner\s*:|владелец\s*:)"
OWNER_RE = re.compile(r"^\s*" + _INTRO + r"[ \t]+(\S+)(?:\s+(.*))?\s*$", re.IGNORECASE | re.DOTALL)
SUBCOMMANDS = {"off", "выкл", "выход", "status", "статус"}
# где угодно в тексте (журналы, вывод инструментов): «/owner XXX» → маркер; слово дальше не уходит
_ANY_RE = re.compile(r"(" + _INTRO + r"[ \t]+)(\S+)", re.IGNORECASE)


def parse(text: str):
    """(кандидат, остаток) или None. Подкоманды /owner off|status — не кандидаты."""
    m = OWNER_RE.match(text or "")
    if not m or m.group(1).lower() in SUBCOMMANDS:
        return None
    return m.group(1), (m.group(2) or "").strip()


def scrub(text: str, marker: str = MARKER) -> str:
    """Убрать возможное слово после «/owner», «владелец:» в любом тексте (журналы, вывод, история)."""
    if not isinstance(text, str) or not text:
        return text
    return _ANY_RE.sub(lambda m: m.group(1) + marker if m.group(2).lower() not in SUBCOMMANDS else m.group(0), text)


def load_params(path: str = WORD_PATH) -> dict | None:
    try:
        d = json.load(open(path, encoding="utf-8"))
        if d.get("alg") != "scrypt":
            return None
        return {"n": int(d["n"]), "r": int(d["r"]), "p": int(d["p"]), "salt": base64.b64decode(d["salt"]),
                "hash": base64.b64decode(d["hash"]), "dklen": len(base64.b64decode(d["hash"]))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def derive(word: str, prm: dict) -> bytes:
    return hashlib.scrypt(word.strip().encode("utf-8"), salt=prm["salt"], n=prm["n"], r=prm["r"], p=prm["p"],
                          maxmem=MAXMEM, dklen=prm["dklen"])


def file_sha256(path: str) -> str:
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        return ""


class OwnerAuth:
    def __init__(self, word_path: str = WORD_PATH, state_path: str | None = STATE_PATH,
                 session_s: int = SESSION_S, clock=time.time):
        self.word_path, self.state_path, self.session_s, self.clock = word_path, state_path, session_s, clock
        self.lock = threading.Lock()
        self.until = 0.0
        self.state = {"fails": 0, "next_try": 0.0, "locked_until": 0.0}
        try:
            if state_path and os.path.exists(state_path):
                s = json.load(open(state_path))
                self.state.update({k: s[k] for k in self.state if isinstance(s.get(k), (int, float))})
        except (OSError, ValueError):
            pass

    def configured(self) -> bool:
        return load_params(self.word_path) is not None

    def _save(self) -> None:
        if not self.state_path:
            return
        try:
            os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
            tmp = self.state_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.state, f)
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def wait_s(self) -> int:
        """Сколько секунд ждать до следующей попытки (0 — можно)."""
        now = self.clock()
        return max(0, int(max(self.state["locked_until"], self.state["next_try"]) - now + 0.999))

    def verify(self, word: str) -> dict:
        """{"ok": bool, "reason": ok|wrong|wait|locked|not_configured, "wait": s}. Слово нигде не сохраняется."""
        with self.lock:
            prm = load_params(self.word_path)
            if prm is None:
                return {"ok": False, "reason": "not_configured", "wait": 0}
            w = self.wait_s()
            if w:
                return {"ok": False, "reason": "locked" if self.state["locked_until"] > self.clock() else "wait",
                        "wait": w}
            ok = hmac.compare_digest(derive(word or "", prm), prm["hash"])
            now = self.clock()
            if ok:
                self.state = {"fails": 0, "next_try": 0.0, "locked_until": 0.0}
                self.until = now + self.session_s
                self._save()
                return {"ok": True, "reason": "ok", "wait": 0}
            f = self.state["fails"] + 1
            self.state["fails"] = f
            if f >= MAX_FAILS:
                self.state["locked_until"] = now + LOCK_S
                self.state["fails"] = 0
            self.state["next_try"] = now + min(2 ** f, MAX_DELAY_S)
            self._save()
            return {"ok": False, "reason": "wrong", "wait": self.wait_s()}

    def active(self) -> bool:
        return self.clock() < self.until

    def remaining_s(self) -> int:
        return max(0, int(self.until - self.clock()))

    def end(self) -> None:
        self.until = 0.0

    def intake(self, text: str, *, human: bool) -> dict:
        """Сообщение из чата → {"text": очищенный текст, "attempt": bool, "result": verify()|None, "rest": приказ}.
        human=False (очередь от модели, служебный канал): слово не проверяется, только вырезается."""
        p = parse(text)
        if p is None:
            return {"text": scrub(text), "attempt": False, "result": None, "rest": ""}
        word, rest = p
        if not human:
            return {"text": (REJECTED + " " + rest).strip(), "attempt": True,
                    "result": {"ok": False, "reason": "not_human", "wait": 0}, "rest": rest}
        r = self.verify(word)
        word = None  # noqa: F841 — не держим слово дольше проверки
        mark = MARKER if r["ok"] else REJECTED
        return {"text": (mark + " " + rest).strip(), "attempt": True, "result": r, "rest": rest}


def describe_result(r: dict, remaining_s: int, lang: str = "ru") -> str:
    en = lang == "en"
    if r["ok"]:
        m = max(1, remaining_s // 60)
        return (f"Owner mode is on for {m} min. Owner orders have top priority and confirm global actions. "
                "«/owner off» ends it.") if en else \
            (f"Режим владельца включён на {m} мин: приказы владельца — высший приоритет, глобальные действия "
             "подтверждаются его словом. «/owner off» — выйти.")
    reason, w = r.get("reason"), r.get("wait", 0)
    if reason == "not_configured":
        return "Owner word is not configured on this system." if en else "Кодовое слово владельца в этой системе не задано."
    if reason == "not_human":
        return ("The owner word is accepted only from a message typed in the chat." if en else
                "Кодовое слово принимается только из сообщения, набранного человеком в чате.")
    if reason == "locked":
        return (f"Too many wrong attempts: owner word is locked for {w} s." if en else
                f"Слишком много неверных попыток: ввод слова заблокирован на {w} с.")
    if reason == "wait":
        return f"Wait {w} s before the next attempt." if en else f"Подождите {w} с до следующей попытки."
    return (f"Wrong owner word. Next attempt in {w} s." if en else
            f"Неверное слово владельца. Следующая попытка — через {w} с.")

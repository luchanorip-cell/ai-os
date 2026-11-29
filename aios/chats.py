"""
Несколько чатов и очередь задач aiosd. Хранилище JSON (атомарная запись): у каждого чата своя история
для модели, своя скользящая выжимка, своя лента (для окон) и своя очередь сообщений.
Очередь: пока модель занята, новые сообщения встают в очередь (видна над полем ввода); выполняются
по одному, по порядку; «выполнить сейчас» — поставить первым. Только стандартная библиотека.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid

MAIN_TITLE = {"ru": "Основной", "en": "Main"}
NEW_TITLE = {"ru": "Новый чат", "en": "New chat"}
MAX_CHATS = 100
MAX_QUEUE = 50
MAX_TITLE = 60
MAX_TEXT = 8000
LOG_KEEP = 300


class ChatError(ValueError):
    pass


def _title(text: str) -> str:
    t = " ".join(str(text or "").split())[:MAX_TITLE]
    if not t:
        raise ChatError("пустое название")
    return t


def auto_title(first_message: str, n: int = 40) -> str:
    """Название нового чата по первому сообщению: первые слова, без переноса строк."""
    t = " ".join(first_message.split())
    return (t[:n].rsplit(" ", 1)[0] + "…") if len(t) > n and " " in t[:n] else (t[:n] or "…")


class ChatStore:
    def __init__(self, path: str | None, lang: str = "ru"):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"schema": 1, "current": "", "chats": {}, "order": [], "n": 0}
        self.dirty = False
        if path and os.path.exists(path):
            try:
                d = json.load(open(path, encoding="utf-8"))
                if isinstance(d, dict) and isinstance(d.get("chats"), dict):
                    self.data.update(d)
            except (OSError, ValueError):
                os.replace(path, path + ".broken")
        if not self.data["chats"]:
            self.create(MAIN_TITLE.get(lang, MAIN_TITLE["ru"]), switch=True, cid="main")
        if self.data["current"] not in self.data["chats"]:
            self.data["current"] = self.data["order"][0]

    # --- хранение ------------------------------------------------------------------------------
    def save(self) -> None:
        if not self.path:
            return
        with self.lock:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            data = dict(self.data, chats={k: v for k, v in self.data["chats"].items() if not k.startswith("_")},
                        order=[k for k in self.data["order"] if not k.startswith("_")])
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
            self.dirty = False

    def touch(self) -> None:
        self.dirty = True

    # --- чаты ----------------------------------------------------------------------------------
    @property
    def current(self) -> str:
        return self.data["current"]

    def get(self, cid: str | None = None) -> dict:
        cid = cid or self.current
        c = self.data["chats"].get(cid)
        if c is None:
            raise ChatError(f"нет чата {cid}")
        return c

    def create(self, title: str, *, switch: bool = True, cid: str | None = None, now: float | None = None) -> dict:
        with self.lock:
            if len(self.data["chats"]) >= MAX_CHATS:
                raise ChatError(f"не больше {MAX_CHATS} чатов")
            cid = cid or uuid.uuid4().hex[:10]
            now = now or time.time()
            c = {"id": cid, "title": _title(title), "created": now, "updated": now, "history": [], "summary": "",
                 "started": now, "log": [], "queue": [], "auto_title": True}
            self.data["chats"][cid] = c
            self.data["order"].insert(0, cid)
            if switch:
                self.data["current"] = cid
            self.touch()
            return c

    def rename(self, cid: str, title: str) -> dict:
        with self.lock:
            c = self.get(cid)
            c["title"], c["auto_title"] = _title(title), False
            self.touch()
            return c

    def switch(self, cid: str) -> dict:
        with self.lock:
            c = self.get(cid)
            self.data["current"] = cid
            self.touch()
            return c

    def delete(self, cid: str, *, confirm: bool = False, lang: str = "ru") -> str:
        """Удаление — только с подтверждением пользователя (confirm=True из диалога окна)."""
        if not confirm:
            raise ChatError("удаление чата требует подтверждения пользователя")
        with self.lock:
            self.get(cid)
            del self.data["chats"][cid]
            self.data["order"].remove(cid)
            if not self.data["chats"]:
                self.create(MAIN_TITLE.get(lang, MAIN_TITLE["ru"]), switch=True)
            if self.data["current"] not in self.data["chats"]:
                self.data["current"] = self.data["order"][0]
            self.touch()
            return self.data["current"]

    def listing(self) -> list[dict]:
        with self.lock:
            out = []
            for cid in self.data["order"]:
                if cid.startswith("_"):  # служебные (тихий режим) — не показываются
                    continue
                c = self.data["chats"][cid]
                out.append({"id": cid, "title": c["title"], "updated": c["updated"], "current": cid == self.current,
                            "messages": len(c["history"]), "queued": len(c["queue"])})
            return out

    def bump(self, cid: str, now: float | None = None) -> None:
        """Чат с новой активностью — наверх списка."""
        with self.lock:
            c = self.get(cid)
            c["updated"] = now or time.time()
            if cid in self.data["order"]:
                self.data["order"].remove(cid)
            self.data["order"].insert(0, cid)
            self.touch()

    def maybe_autotitle(self, cid: str, first_message: str, lang: str = "ru") -> None:
        c = self.get(cid)
        if c.get("auto_title") and c["title"] in (NEW_TITLE["ru"], NEW_TITLE["en"]) and first_message.strip():
            c["title"] = auto_title(first_message)
            self.touch()

    # --- лента (что видят окна) ----------------------------------------------------------------
    def log_add(self, cid: str, entry: dict) -> dict:
        with self.lock:
            self.data["n"] += 1
            e = dict(entry, n=self.data["n"], chat=cid)
            log = self.get(cid)["log"]
            log.append(e)
            del log[:-LOG_KEEP]
            self.touch()
            return e

    def log_since(self, cid: str, since: int) -> list[dict]:
        with self.lock:
            return [e for e in self.get(cid)["log"] if e["n"] > since]

    # --- очередь -------------------------------------------------------------------------------
    def queue_add(self, cid: str, text: str, *, source: str = "user", now: float | None = None) -> dict:
        text = str(text or "").strip()
        if not text:
            raise ChatError("пустое сообщение")
        with self.lock:
            q = self.get(cid)["queue"]
            if len(q) >= MAX_QUEUE:
                raise ChatError(f"в очереди не больше {MAX_QUEUE} сообщений")
            it = {"id": uuid.uuid4().hex[:8], "text": text[:MAX_TEXT], "ts": now or time.time(), "source": source,
                  "chat": cid, "prio": 0}
            q.append(it)
            self.touch()
            return it

    def _find(self, qid: str) -> tuple[dict, int]:
        for c in self.data["chats"].values():
            for i, it in enumerate(c["queue"]):
                if it["id"] == qid:
                    return c, i
        raise ChatError(f"нет пункта очереди {qid}")

    def queue_remove(self, qid: str) -> dict:
        with self.lock:
            c, i = self._find(qid)
            self.touch()
            return c["queue"].pop(i)

    def queue_edit(self, qid: str, text: str) -> dict:
        text = str(text or "").strip()
        if not text:
            raise ChatError("пустое сообщение")
        with self.lock:
            c, i = self._find(qid)
            c["queue"][i]["text"] = text[:MAX_TEXT]
            self.touch()
            return c["queue"][i]

    def queue_run_now(self, qid: str, now: float | None = None) -> dict:
        """«Выполнить сейчас»: пункт становится первым (следующим после текущего хода)."""
        with self.lock:
            c, i = self._find(qid)
            it = c["queue"].pop(i)
            it["prio"] = now or time.time()
            c["queue"].insert(0, it)
            self.touch()
            return it

    def queue_clear(self, cid: str | None = None) -> int:
        with self.lock:
            chats = [self.get(cid)] if cid else list(self.data["chats"].values())
            n = sum(len(c["queue"]) for c in chats)
            for c in chats:
                c["queue"] = []
            self.touch()
            return n

    def queue_list(self, cid: str | None = None) -> list[dict]:
        with self.lock:
            return [dict(it) for it in self.get(cid)["queue"]]

    def queue_next(self) -> dict | None:
        """Следующий пункт: сначала «выполнить сейчас» (последний нажатый), затем по времени постановки."""
        with self.lock:
            best = None
            for cid, c in self.data["chats"].items():
                if cid.startswith("_"):
                    continue
                for it in c["queue"][:1]:
                    key = (-it.get("prio", 0), it["ts"])
                    if best is None or key < best[0]:
                        best = (key, c, it)
            if not best:
                return None
            _k, c, it = best
            c["queue"].pop(0)
            self.touch()
            return it

    def queue_total(self) -> int:
        with self.lock:
            return sum(len(c["queue"]) for c in self.data["chats"].values())


def split_requests(text: str) -> list[str]:
    """Простая эвристика для подсказки модели: нумерованный/маркированный список → отдельные пункты."""
    import re
    items = [m.strip() for m in re.split(r"(?m)^\s*(?:\d+[.)]|[-•*])\s+", text) if m.strip()]
    return items if len(items) > 1 else [text.strip()]


def migrate_legacy(store: ChatStore, *, history: list, summary: str, transcript: list, lang: str = "ru") -> bool:
    """Перенос существующей истории (одного диалога в памяти aiosd) в чат «Основной»."""
    main = store.data["chats"].get("main")
    if main is None or main["history"] or main["log"] or not (history or summary or transcript):
        return False
    main["history"], main["summary"] = list(history), summary
    for e in transcript:
        store.log_add("main", {k: v for k, v in e.items() if k not in ("n", "chat")})
    store.touch()
    return True

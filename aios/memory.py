"""Постоянная память ИИ-ОС: все чаты и события ОС в локальной SQLite с гибридным поиском.

* Хранилище — один файл SQLite (stdlib sqlite3): таблица items + полнотекстовый индекс FTS5 (bm25).
* Семантика — эмбеддинги multilingual-e5-small (Q8_0, 132 МБ, ~190–280 МБ RSS, 384 измерения, русский)
  от llama-server --embedding на 127.0.0.1:8091; векторы лежат BLOB'ами (float32). Поиск (memory_vec):
  индекс в памяти с int8-квантованием (в 4 раза меньше RAM) или sqlite-vec (vec0), если расширение есть
  и записей больше memory_vec.VEC_EXT_MIN_ITEMS. В Alpine 3.24 пакета sqlite-vec нет — работает int8-индекс.
* Управление (memory_admin): фильтр, правка, закрепление, забывание, экспорт/импорт для страницы
  «Память» в настройках; источник и закрепление лежат в meta.
* Если сервер эмбеддингов не запущен — работает только FTS5 (префиксы слов: русская морфология без стеммера).
* Итог поиска — слияние двух ранжирований (Reciprocal Rank Fusion), свежие записи слегка выше.
Без сети, без GPU, без зависимостей вне stdlib — подходит для Alpine/musl.
"""
from __future__ import annotations

import array
import json
import math
import os
import re
import sqlite3
import threading
import time
import urllib.request

try:
    from aios import memory_admin, memory_vec
except ImportError:  # запуск рядом с модулями (тесты задач)
    import memory_admin  # type: ignore
    import memory_vec  # type: ignore

KINDS = ("chat", "event", "note", "fact", "preference")
_WORD = re.compile(r"[\w-]{2,}", re.UNICODE)
STOP = {"и", "в", "во", "на", "с", "со", "по", "к", "у", "о", "об", "из", "за", "не", "что", "как", "это", "мы", "я",
        "ты", "вы", "он", "она", "мне", "меня", "the", "a", "an", "of", "to", "in", "is", "and", "or", "for", "ли", "же"}


class Embedder:
    """Клиент /v1/embeddings (llama-server --embedding). e5 требует префиксы «query: » / «passage: »."""

    def __init__(self, url: str = "http://127.0.0.1:8091/v1/embeddings", timeout: float = 10.0):
        self.url, self.timeout = url, timeout
        self.down_until = 0.0

    def embed(self, texts: list[str], kind: str = "passage") -> list[list[float]] | None:
        if time.time() < self.down_until or not texts:
            return None
        body = json.dumps({"input": [f"{kind}: {t[:2000]}" for t in texts]}).encode()
        try:
            req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.load(r)["data"]
            return [d["embedding"] for d in sorted(data, key=lambda d: d.get("index", 0))]
        except (OSError, ValueError, KeyError):
            self.down_until = time.time() + 60  # не долбим выключенный сервер
            return None


def _pack(v: list[float]) -> bytes:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return array.array("f", (x / n for x in v)).tobytes()


def _unpack(b: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(b)
    return a


def fts_query(text: str) -> str:
    """Запрос FTS5: значимые слова как префиксы (первые 5 букв) через OR — «калькулятор» найдёт «калькулятора»."""
    words = [w.lower() for w in _WORD.findall(text or "")]
    terms = []
    for w in words:
        if w in STOP or w.isdigit() and len(w) < 3:
            continue
        stem = w[:5] if len(w) > 5 else w
        t = '"' + stem.replace('"', "") + '"*'
        if t not in terms:
            terms.append(t)
    return " OR ".join(terms[:12])


class MemoryStore:
    def __init__(self, path: str, embedder: Embedder | None = None):
        self.path, self.embedder = path, embedder
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.lock = threading.Lock()
        self._local = threading.local()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL,
                text TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', vec BLOB);
            CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(text, content='items', content_rowid='id',
                tokenize='unicode61 remove_diacritics 2');
            CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
                INSERT INTO items_fts(rowid, text) VALUES (new.id, new.text); END;
            CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
                INSERT INTO items_fts(items_fts, rowid, text) VALUES('delete', old.id, old.text); END;
            CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE OF text ON items BEGIN
                INSERT INTO items_fts(items_fts, rowid, text) VALUES('delete', old.id, old.text);
                INSERT INTO items_fts(rowid, text) VALUES (new.id, new.text); END;
        """)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        self.vec_ext = self._load_vec_ext()
        self.index: memory_vec.VectorIndex | None = None
        self.index_dim = 0
        self.migration: dict = {}

    def _load_vec_ext(self) -> bool:
        """sqlite-vec (vec0) как загружаемое расширение; в Alpine 3.24 его нет — тогда int8-индекс в Python."""
        try:
            self.db.enable_load_extension(True)
            for name in ("vec0", "/usr/lib/sqlite-vec/vec0", "/usr/lib/aios/modules/vec0"):
                try:
                    self.db.load_extension(name)
                    return True
                except sqlite3.OperationalError:
                    continue
        except (AttributeError, sqlite3.OperationalError):
            pass
        finally:
            try:
                self.db.enable_load_extension(False)
            except (AttributeError, sqlite3.OperationalError):
                pass
        return False

    def vec_backend(self) -> str:
        n = self.count()
        if memory_vec.should_use_vec_ext(sqlite3.sqlite_version, self.vec_ext, n):
            return "sqlite-vec"
        return "int8 (Python)"

    def _index(self, dim: int = memory_vec.DIM) -> memory_vec.VectorIndex | None:
        """Индекс векторов строится один раз при первом поиске (миграция векторы чужой размерности —
        на пересчёт). dim — размерность модели эмбеддингов (e5-small: 384)."""
        if self.index is not None and self.index_dim == dim:
            return self.index
        with self.lock:
            rows = self.db.execute("SELECT id, vec FROM items").fetchall()
            plan = memory_vec.migration_plan(rows, dim)
            if plan["bad"]:
                self.db.executemany("UPDATE items SET vec=NULL WHERE id=?", [(i,) for i in plan["bad"]])
                self.db.commit()
            self.migration = {k: len(v) for k, v in plan.items()}
            idx = memory_vec.VectorIndex(dim, quantized=True)
            good = set(plan["ok"])
            for rid, blob in rows:
                if rid in good:
                    idx.add(rid, list(_unpack(blob)))
            self.index, self.index_dim = idx, dim
        return idx

    def _index_put(self, rid: int, blob: bytes | None) -> None:
        if self.index is not None and blob and len(blob) == self.index_dim * 4:
            self.index.add(rid, list(_unpack(blob)))

    def add(self, kind: str, text: str, meta: dict | None = None, ts: float | None = None) -> int:
        if kind not in KINDS:
            raise ValueError(f"kind: {KINDS}")
        text = (text or "").strip()[:4000]
        if not text:
            return 0
        vec = None
        if self.embedder:
            e = self.embedder.embed([text])
            vec = _pack(e[0]) if e else None
        with self.lock:
            cur = self.db.execute("INSERT INTO items(ts, kind, text, meta, vec) VALUES (?,?,?,?,?)",
                                  (ts or time.time(), kind, text, json.dumps(meta or {}, ensure_ascii=False), vec))
            self.db.commit()
            rid = cur.lastrowid
        self._index_put(rid, vec)
        return rid

    def backfill(self, limit: int = 200) -> int:
        """Досчитать векторы для записей, добавленных без сервера эмбеддингов."""
        if not self.embedder:
            return 0
        with self.lock:
            rows = self.db.execute("SELECT id, text FROM items WHERE vec IS NULL ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        done = 0
        for i in range(0, len(rows), 16):
            chunk = rows[i:i + 16]
            e = self.embedder.embed([t for _, t in chunk])
            if not e:
                break
            with self.lock:
                packed = [(_pack(v), rid) for v, (rid, _) in zip(e, chunk)]
                self.db.executemany("UPDATE items SET vec=? WHERE id=?", packed)
                self.db.commit()
            for blob, rid in packed:
                self._index_put(rid, blob)
            done += len(chunk)
        return done

    def _read(self) -> sqlite3.Connection:
        # Чтение — через своё соединение в каждом потоке: общий курсор из параллельных запросов HTTP
        # иногда отдавал чужой результат (None вместо строки). WAL позволяет читать без блокировки записи.
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = sqlite3.connect(self.path, check_same_thread=False)
        return con

    def count(self) -> int:
        return self._read().execute("SELECT count(*) FROM items").fetchone()[0]

    def recent(self, n: int = 10, kind: str | None = None) -> list[dict]:
        q = "SELECT id, ts, kind, text, meta FROM items" + (" WHERE kind=?" if kind else "") + " ORDER BY id DESC LIMIT ?"
        rows = self._read().execute(q, ((kind, n) if kind else (n,))).fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(r) -> dict:
        return {"id": r[0], "ts": r[1], "kind": r[2], "text": r[3], "meta": json.loads(r[4] or "{}")}

    def search(self, query: str, k: int = 5, kinds: tuple | None = None, exclude_ids: set | None = None,
               min_cos: float = 0.78) -> list[dict]:
        exclude_ids = exclude_ids or set()
        ranks: dict[int, float] = {}
        q = fts_query(query)
        with self.lock:
            if q:
                try:
                    fts = self._read().execute("SELECT rowid FROM items_fts WHERE items_fts MATCH ? ORDER BY bm25(items_fts) "
                                          "LIMIT 30", (q,)).fetchall()
                except sqlite3.OperationalError:
                    fts = []
                for pos, (rid,) in enumerate(fts):
                    ranks[rid] = ranks.get(rid, 0) + 1.0 / (60 + pos)
        qv = self.embedder.embed([query], kind="query") if self.embedder and query.strip() else None
        idx = self._index(len(qv[0])) if qv and qv[0] else None
        with self.lock:
            if qv and idx is not None:
                scored = [(c, rid) for rid, c in idx.search(list(qv[0]), k=60, min_cos=min_cos)]
                # e5 даёт «сжатые» косинусы (0.75–0.9): берём только близкие к лучшему
                if scored:
                    scored = [x for x in scored if x[0] >= scored[0][0] - 0.04]
                for pos, (_c, rid) in enumerate(scored[:30]):
                    ranks[rid] = ranks.get(rid, 0) + 1.0 / (60 + pos)
            if not ranks:
                return []
            ids = [i for i in ranks if i not in exclude_ids]
            if not ids:
                return []
            rows = self.db.execute(f"SELECT id, ts, kind, text, meta FROM items WHERE id IN ({','.join('?' * len(ids))})",
                                   ids).fetchall()
        now = time.time()
        out = []
        for r in rows:
            item = self._row(r)
            if kinds and item["kind"] not in kinds:
                continue
            age_days = max(0.0, (now - item["ts"]) / 86400)
            item["score"] = ranks[item["id"]] * (1.0 + 0.15 / (1.0 + age_days))  # свежие чуть выше
            out.append(item)
        out.sort(key=lambda x: x["score"], reverse=True)
        return out[:k]

    def forget(self, item_id: int) -> bool:
        with self.lock:
            n = self.db.execute("DELETE FROM items WHERE id=?", (item_id,)).rowcount
            self.db.commit()
        if self.index is not None:
            self.index.remove(item_id)
        return n > 0

    # --- страница «Память» ------------------------------------------------------------------
    @staticmethod
    def admin_view(item: dict) -> dict:
        meta = item.get("meta") or {}
        return {"id": item["id"], "ts": item["ts"], "kind": item["kind"], "text": item["text"],
                "source": meta.get("source") or {"chat": "chat", "event": "system"}.get(item["kind"], "panel"),
                "pinned": bool(meta.get("pinned"))}

    def admin_items(self, limit: int = 5000) -> list[dict]:
        rows = self._read().execute("SELECT id, ts, kind, text, meta FROM items ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self.admin_view(self._row(r)) for r in rows]

    def pinned(self, n: int = 5) -> list[dict]:
        return [self._row(r) for r in self._read().execute(
            "SELECT id, ts, kind, text, meta FROM items WHERE json_extract(meta, '$.pinned') = 1 ORDER BY id DESC LIMIT ?",
            (n,)).fetchall()]

    def admin_apply(self, action: str, now: float | None = None, **kw) -> int:
        """Действие страницы «Память» (memory_admin.apply_action) — разница записывается в базу."""
        before = self.admin_items()
        if action == "forget_older":
            kw.setdefault("now", now or time.time())
        after, changed = memory_admin.apply_action(before, action, **kw)
        if not changed:
            return 0
        keep = {i["id"]: i for i in after}
        with self.lock:
            for old in before:
                new = keep.get(old["id"])
                if new is None:
                    self.db.execute("DELETE FROM items WHERE id=?", (old["id"],))
                    continue
                if new["pinned"] != old["pinned"]:
                    meta = json.loads(self.db.execute("SELECT meta FROM items WHERE id=?", (old["id"],)).fetchone()[0] or "{}")
                    meta["pinned"] = bool(new["pinned"])
                    self.db.execute("UPDATE items SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), old["id"]))
                if new["text"] != old["text"]:
                    self.db.execute("UPDATE items SET text=?, vec=NULL WHERE id=?", (new["text"], old["id"]))
            self.db.commit()
        self.index = None  # перестроить при следующем поиске; правленые записи досчитает backfill
        return changed

    def admin_export(self) -> str:
        return memory_admin.export_json(self.admin_items())

    def admin_import(self, text: str, now: float | None = None) -> dict:
        existing = self.admin_items()
        merged, report = memory_admin.import_json(text, existing, now=now or time.time())
        known = {i["id"] for i in existing}
        for it in merged:
            if it["id"] in known:
                continue
            kind = it["kind"] if it["kind"] in KINDS else "note"
            self.add(kind, it["text"], {"source": "import", "pinned": bool(it.get("pinned"))}, ts=it["ts"])
        return report

    def admin_stats(self, now: float | None = None) -> dict:
        st = memory_admin.stats(self.admin_items(), now=now or time.time())
        st["by_kind"]["chat"] = sum(1 for i in self.admin_items() if i["kind"] == "chat")
        st["backend"] = self.vec_backend()
        st["vectors"] = len(self.index) if self.index is not None else None
        return st


def item_chat(item: dict) -> str:
    """Чат записи памяти: meta.chat_id; прежние записи диалога (до нескольких чатов) — «Основной» (main)."""
    meta = item.get("meta") or {}
    if meta.get("chat_id"):
        return str(meta["chat_id"])
    return "main" if item.get("kind") == "chat" else ""


def scope_sort(items: list[dict], chat_id: str) -> list[dict]:
    """Сначала записи текущего чата (по релевантности), затем остальные — порядок внутри групп сохраняется."""
    return [i for i in items if item_chat(i) == chat_id] + [i for i in items if item_chat(i) != chat_id]


def render_scoped(pinned: list[dict], hits: list[dict], chat_id: str, lang: str = "ru",
                  max_chars: int = 1600) -> str:
    """Блок памяти с приоритетом текущего чата: закреплённое, «из этого чата раньше», «из других чатов /
    общая память». Общий лимит max_chars (~токены × 3)."""
    en = lang == "en"
    own = [i for i in hits if item_chat(i) == chat_id]
    other = [i for i in hits if item_chat(i) != chat_id]
    groups = [(("Pinned by the user:" if en else "Закреплено пользователем:"), pinned),
              (("Earlier in this chat:" if en else "Из этого чата раньше:"), own),
              (("From other chats / shared memory (may be outdated; the current chat wins on conflict):" if en else
                "Из других чатов / общая память (может быть устаревшим; при противоречии верен текущий чат):"), other)]
    lines, size = [], 0
    for head, items in groups:
        if not items:
            continue
        block = []
        for it in items:
            day = time.strftime("%d.%m %H:%M", time.localtime(it["ts"]))
            ln = f"- [{day}, {it['kind']}] " + " ".join(it["text"].split())[:300]
            if size + len(head) + len(ln) > max_chars:
                break
            block.append(ln)
            size += len(ln)
        if block:
            lines += [head] + block
            size += len(head)
    return "\n".join(lines)


def render_memories(items: list[dict], lang: str = "ru", max_chars: int = 1200) -> str:
    """Блок «воспоминаний» для системного промпта."""
    if not items:
        return ""
    head = "Воспоминания из прошлых чатов и событий ОС (могут быть устаревшими):" if lang == "ru" else \
        "Memories from past chats and OS events (may be outdated):"
    lines, size = [head], len(head)
    for it in items:
        day = time.strftime("%d.%m %H:%M", time.localtime(it["ts"]))
        ln = f"- [{day}, {it['kind']}] " + " ".join(it["text"].split())[:300]
        if size + len(ln) > max_chars:
            break
        lines.append(ln)
        size += len(ln)
    return "\n".join(lines)

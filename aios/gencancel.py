"""Остановка генерации: отмена запроса к модели и запущенных инструментов.

Один объект Cancel на aiosd. Ход диалога вызывает begin(), запросы к модели идут через post_json()
(http.client: соединение можно оборвать из другого потока — llama-server при обрыве клиента прекращает
генерацию), инструменты — через run_proc() (своя группа процессов, stop() убивает её целиком).
Остановка: /stop, «стоп», «stop», Esc/кнопка «Стоп» в чате → POST /api/stop → stop().
"""
from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import threading
import time
import urllib.parse

STOP_WORDS = {"/stop", "/стоп", "стоп", "stop", "остановись", "хватит"}


class Cancelled(Exception):
    """Генерация остановлена пользователем."""


def is_stop_word(text: str) -> bool:
    t = (text or "").strip().lower().rstrip("!. ")
    return t in STOP_WORDS


class Cancel:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ev = threading.Event()
        self._conns: set = set()
        self._procs: set = set()
        self.busy = 0
        self.stops = 0

    # --- ход диалога ---------------------------------------------------------------
    def begin(self) -> None:
        with self._lock:
            self.busy += 1
            self._ev.clear()

    def end(self) -> None:
        with self._lock:
            self.busy = max(0, self.busy - 1)

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()

    def check(self) -> None:
        if self._ev.is_set():
            raise Cancelled("остановлено")

    def stop(self) -> dict:
        """Оборвать всё текущее: соединения с моделью и процессы инструментов."""
        with self._lock:
            was_busy = self.busy > 0
            self._ev.set()
            self.stops += 1
            conns, procs = list(self._conns), list(self._procs)
        for c in conns:
            try:
                if c.sock is not None:
                    c.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass
        killed = 0
        for p in procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                    killed += 1
                except (ProcessLookupError, PermissionError):
                    pass
        if killed:
            time.sleep(0.3)
            for p in procs:
                if p.poll() is None:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
        return {"stopped": was_busy, "connections": len(conns), "processes": killed}

    # --- запрос к модели ------------------------------------------------------------
    def post_json(self, url: str, body: dict, headers: dict, timeout: float = 600) -> dict:
        self.check()
        u = urllib.parse.urlsplit(url)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = cls(u.hostname, u.port, timeout=timeout)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        with self._lock:
            self._conns.add(conn)
        try:
            conn.request("POST", path, body=json.dumps(body).encode("utf-8"), headers=headers)
            r = conn.getresponse()
            raw = r.read()
            if self._ev.is_set():
                raise Cancelled("остановлено")
            if r.status >= 400:
                raise OSError(f"HTTP {r.status}: {raw[:300].decode('utf-8', 'replace')}")
            return json.loads(raw.decode("utf-8"))
        except (OSError, http.client.HTTPException, ValueError):
            if self._ev.is_set():
                raise Cancelled("остановлено") from None
            raise
        finally:
            with self._lock:
                self._conns.discard(conn)
            conn.close()

    # --- инструменты ------------------------------------------------------------------
    def run_proc(self, argv: list[str], timeout: float = 120) -> tuple[int, str]:
        self.check()
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
        with self._lock:
            self._procs.add(p)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out, _ = p.communicate()
            return 124, (out or "")[-3500:] + f"\n(прервано по тайм-ауту {timeout:.0f} с)"
        finally:
            with self._lock:
                self._procs.discard(p)
        if self._ev.is_set():
            raise Cancelled("остановлено")
        return p.returncode, out or ""

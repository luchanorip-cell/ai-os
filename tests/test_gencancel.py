"""остановка генерации (/stop, «стоп», Esc, кнопка «Стоп») и профиль 9router."""
import http.server
import pathlib
import re
import threading
import time

import pytest

from aios import gencancel, model_settings

ROOT = pathlib.Path(__file__).resolve().parents[1]
AIOSD = (ROOT / "scripts/build-image/rootfs/usr/lib/aios/aiosd.py").read_text(encoding="utf-8")
CHAT = (ROOT / "scripts/desktop/files/usr/lib/aios-desktop/chat.py").read_text(encoding="utf-8")


class _Slow(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _Slow.hits.append(time.time())
        time.sleep(8)  # «модель думает»
        try:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"choices": []}')
        except OSError:
            pass

    def log_message(self, *a):
        pass


@pytest.fixture()
def slow_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


@pytest.mark.parametrize("w", ["/stop", "стоп", "Stop", "STOP!", " стоп. ", "/стоп"])
def test_stop_words(w):
    assert gencancel.is_stop_word(w)


@pytest.mark.parametrize("w", ["стоп-кран это что?", "stop the service nginx", "", "/status"])
def test_not_stop_words(w):
    assert not gencancel.is_stop_word(w)


def test_stop_aborts_model_request(slow_server):
    c = gencancel.Cancel()
    c.begin()
    res = {}

    def worker():
        t0 = time.time()
        try:
            c.post_json(slow_server + "/chat/completions", {"stream": False}, {"Content-Type": "application/json"})
            res["r"] = "done"
        except gencancel.Cancelled:
            res["r"] = "cancelled"
        res["dt"] = time.time() - t0

    th = threading.Thread(target=worker)
    th.start()
    while not _Slow.hits:
        time.sleep(0.05)
    st = c.stop()
    th.join(5)
    assert res["r"] == "cancelled" and res["dt"] < 3
    assert st["stopped"] and st["connections"] == 1
    c.end()


def test_stop_kills_running_tool():
    c = gencancel.Cancel()
    c.begin()
    res = {}

    def worker():
        try:
            res["r"] = c.run_proc(["/bin/sh", "-c", "sleep 30; echo late"])
        except gencancel.Cancelled:
            res["r"] = "cancelled"

    th = threading.Thread(target=worker)
    th.start()
    time.sleep(0.5)
    st = c.stop()
    th.join(5)
    assert res["r"] == "cancelled" and st["processes"] == 1


def test_new_turn_clears_stop_and_check_raises():
    c = gencancel.Cancel()
    c.stop()
    with pytest.raises(gencancel.Cancelled):
        c.check()
    c.begin()
    c.check()  # новый ход не наследует старую остановку
    assert c.run_proc(["/bin/sh", "-c", "echo ok"]) == (0, "ok\n")


def test_aiosd_wiring():
    assert 'path == "/api/stop"' in AIOSD
    # стоп-слова обрабатываются до записи в ленту и до D.chat
    chat_block = AIOSD[AIOSD.index('if path == "/chat":'):]
    assert chat_block.index("is_stop_word") < chat_block.index("transcript_add")
    assert "self.cancel.post_json(" in AIOSD and "urllib.request.urlopen(req, timeout=600)" not in AIOSD
    assert "self.cancel.run_proc([\"/bin/sh\"" in AIOSD
    assert 'body["stream"] = False' in AIOSD
    assert "except gencancel.Cancelled" in AIOSD and "self.cancel.end()" in AIOSD


def test_chat_window_stop_button_and_esc():
    assert "Qt.Key_Escape" in CHAT and "stop_generation" in CHAT
    assert re.search(r"def on_send_button\(self\):\s+.*\n\s+if self\.busy:\s+self\.stop_generation\(\)", CHAT)
    assert '"/api/stop"' in CHAT
    assert "self.b_send.setEnabled(False)" not in CHAT  # кнопка не гаснет — она становится «Стоп»
    assert gencancel.STOP_WORDS == eval(re.search(r"STOP_WORDS = (\{[^}]*\})", CHAT).group(1))


def test_9router_profile_has_no_secret():
    p = model_settings.REMOTE_PROFILES["9router"]
    assert p["base_url"] == ""  # адреса по умолчанию нет — только из конфига
    q = model_settings.remote_profile("9router", {"providers": {"9router": {"base_url": "http://router.example:20128/v1"}}})
    assert q["base_url"] == "http://router.example:20128/v1" and q["model"] == "free"
    assert (p["model"], p["tool_model"]) == ("free", "free_strong")
    assert p["token_file"] == "/etc/aios/9router.key"
    assert set(p) == {"base_url", "model", "tool_model", "token_file", "api_key_env"}
    assert '(use_tools and o.get("tool_model"))' in AIOSD
    assert '"token": "***"' in AIOSD


def test_confirm_id_survives_truncation_and_errors():
    assert 'for k in ("pending", "exit_code", "snapshot", "policy")' in AIOSD
    assert "if len(self.pending) == 1:" in AIOSD
    assert "Действие ждёт подтверждения — кнопка «Разрешить»" in AIOSD

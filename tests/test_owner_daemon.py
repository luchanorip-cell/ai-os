"""aiosd + кодовое слово владельца + саморазвитие: слово не попадает в модель, ленту, память, журнал;
режим владельца подтверждает глобальные действия; применение саморазвития без владельца ждёт «Разрешить»."""
import importlib.util
import json
import pathlib
import shutil
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from aios import memory as mm
from aios import owner as O

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_owner import TEST_WORD, make_hash  # noqa: E402
from test_chats_queue import FakeEmb  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
AIOS_LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    sys.path.insert(0, str(AIOS_LIB))
    spec = importlib.util.spec_from_file_location("aiosd_owner_test", AIOS_LIB / "aiosd.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "RUN", str(tmp_path))
    journal = []
    monkeypatch.setattr(m.action_journal, "append_jsonl", lambda path, entry: journal.append(json.dumps(entry,
                                                                                         ensure_ascii=False)))
    d = m.Daemon()
    d.owner = O.OwnerAuth(make_hash(tmp_path / "w.json"), str(tmp_path / "owner_state.json"))
    d.mem = mm.MemoryStore(str(tmp_path / "mem.db"), FakeEmb())
    d.model_ok = True
    d.cfg.setdefault("engine", {})["backend"] = "openai"
    d.cfg["engine"]["openai"] = {"model": "free", "context_tokens": 24000, "base_url": "http://127.0.0.1:9/v1"}
    d.remember = lambda kind, text, **meta: d._remember(kind, text, meta)
    d.seen = []
    d.snapshot = lambda reason: {"ok": True, "name": f"snap-{reason}"}
    d.check_model = lambda: None

    def fake_complete(msgs, use_tools=True):
        d.seen.append(json.loads(json.dumps(msgs)))
        last = msgs[-1]
        if last["role"] == "user" and "удали пакет" in str(last["content"]):
            return {"choices": [{"message": {"content": "", "tool_calls": [{"id": "c1", "type": "function",
                    "function": {"name": "pkg_remove", "arguments": json.dumps({"packages": ["htop"]})}}]}}]}
        return {"choices": [{"message": {"content": "ok"}}]}
    d.complete = fake_complete
    d.handlers["pkg_remove"] = lambda a: "удалено: " + ", ".join(a["packages"])
    m.D = d
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def post(text):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/chat",
                                     data=json.dumps({"message": text}).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=30).read())
    yield d, post, journal
    httpd.shutdown()
    sys.path.remove(str(AIOS_LIB))


def everything(d, journal):
    feed = json.dumps(d.chats.data, ensure_ascii=False)
    mem = str(d.mem.search("владелец слово пакет", k=50)) if d.mem else ""
    return feed + json.dumps(d.seen, ensure_ascii=False) + "\n".join(journal) + mem + json.dumps(d.history)


def test_wrong_word_rejected_and_scrubbed(srv):
    d, post, journal = srv
    r = post("/owner неверное-слово удали пакет htop")
    assert r["owner"]["reason"] == "wrong" and "Неверное слово" in r["reply"] and not d.owner.active()
    assert d.seen == []  # приказ с неверным словом в модель не уходит
    blob = everything(d, journal)
    assert "неверное-слово" not in blob and O.REJECTED in blob
    r = post(f"/owner {TEST_WORD}")
    assert r["owner"]["reason"] == "wait"  # пауза после неудачи: даже верное слово сейчас не проверяется
    assert TEST_WORD not in everything(d, journal)


def test_owner_mode_confirms_global_and_never_leaks(srv, tmp_path):
    d, post, journal = srv
    r = post("удали пакет htop")  # без владельца — ждёт «Разрешить»
    assert r["tool_calls"][0].get("pending")
    r = post(f"/owner {TEST_WORD}")
    assert r["owner"]["ok"] and "Режим владельца включён" in r["reply"] and d.owner.active()
    r = post(f"/владелец {TEST_WORD} удали пакет htop")
    assert r["tool_calls"][0]["result"].startswith("удалено") and not r["tool_calls"][0].get("pending")
    assert "владельц" in r["tool_calls"][0]["policy"]
    sent = json.dumps(d.seen[-1], ensure_ascii=False)
    assert O.MARKER in sent and "Сейчас активен режим владельца" in sent
    blob = everything(d, journal)
    assert TEST_WORD not in blob
    for f in tmp_path.rglob("*"):  # память (sqlite), состояние владельца, чаты — нигде нет слова
        if f.is_file():
            assert TEST_WORD.encode() not in f.read_bytes(), f
    assert d.command("/owner status").startswith("Режим владельца включён")
    d.command("/owner off")
    r = post("удали пакет htop")
    assert r["tool_calls"][0].get("pending")


def test_service_channel_and_model_queue_do_not_activate(srv):
    d, post, journal = srv
    r = post(f"@svc /owner {TEST_WORD}")
    assert not d.owner.active() and "только из сообщения" in r["reply"]
    d.chats.queue_add("main", f"/owner {TEST_WORD}", source="model")
    d.queue_step()
    assert not d.owner.active() and TEST_WORD not in everything(d, journal).replace(
        json.dumps(f"/owner {TEST_WORD}", ensure_ascii=False)[1:-1], "")


@pytest.mark.skipif(shutil.which("git") is None, reason="нет git")
def test_self_improve_tools_flow(srv, tmp_path):
    d, post, journal = srv
    out, rec = d.run_tool("self_improve_propose", {"title": "Подпись", "changes": [
        {"path": "prompts/sign.md", "content": "В конце ответа ставь «— ИИ-ОС».\n"}]}, confirmed=False)
    assert "проверки пройдены" in out and not rec.get("pending")
    pid = out.split()[1].rstrip(":")
    out, rec = d.run_tool("self_improve_apply", {"id": pid}, confirmed=False)
    assert rec.get("pending")  # глобальное действие — кнопка «Разрешить»
    out, rec = d.confirm_run(rec["pending"])
    assert "применено" in out and "«— ИИ-ОС»" in d.system_prompt()
    assert "Подпись" in d.command("/self")
    out, _ = d.run_tool("self_improve_rollback", {"id": pid}, confirmed=True)
    assert "откачено" in out and "«— ИИ-ОС»" not in d.system_prompt()
    # описание инструмента через tools/overrides.json
    out, _ = d.run_tool("self_improve_propose", {"title": "Описание", "changes": [
        {"path": "tools/overrides.json", "content": json.dumps({"hw_info": {"description": "Сведения о железе (новое)."}})}]},
        confirmed=False)
    pid = out.split()[1].rstrip(":")
    d.run_tool("self_improve_apply", {"id": pid}, confirmed=True)
    assert any(t["function"]["description"] == "Сведения о железе (новое)." for t in d.tools_openai)
    out, _ = d.run_tool("self_improve_propose", {"title": "плохо", "changes": [
        {"path": "ui/owner.py", "content": "x"}]}, confirmed=False)
    assert out.startswith("не принято") and "защищённый" in out

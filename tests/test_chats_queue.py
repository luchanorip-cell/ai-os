"""Несколько чатов (своя история и выжимка, приоритет памяти текущего чата) и очередь задач aiosd."""
import importlib.util
import json
import pathlib
import sys
import time

import pytest

from aios import chats as C
from aios import memory as mm

ROOT = pathlib.Path(__file__).resolve().parents[1]
AIOS_LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"


# --- хранилище ------------------------------------------------------------------------------------
def test_store_create_rename_switch_delete(tmp_path):
    p = str(tmp_path / "chats.json")
    st = C.ChatStore(p)
    assert [c["title"] for c in st.listing()] == ["Основной"] and st.current == "main"
    c = st.create("Новый чат")
    assert st.current == c["id"]
    st.maybe_autotitle(c["id"], "Настрой мне, пожалуйста, тёмную тему и обои с горами на рабочем столе")
    assert st.get(c["id"])["title"].startswith("Настрой мне") and st.get(c["id"])["title"].endswith("…")
    st.rename(c["id"], "  Тема   и обои ")
    assert st.get(c["id"])["title"] == "Тема и обои"
    with pytest.raises(C.ChatError):
        st.rename(c["id"], "   ")
    st.switch("main")
    with pytest.raises(C.ChatError):
        st.delete(c["id"])  # без подтверждения пользователя — нельзя
    st.save()
    st2 = C.ChatStore(p)
    assert {x["title"] for x in st2.listing()} == {"Основной", "Тема и обои"} and st2.current == "main"
    st2.delete(c["id"], confirm=True)
    assert [x["id"] for x in st2.listing()] == ["main"]
    st2.delete("main", confirm=True)  # последний чат — сразу новый «Основной»
    assert len(st2.listing()) == 1 and st2.listing()[0]["title"] == "Основной"


def test_store_english_and_hidden(tmp_path):
    st = C.ChatStore(str(tmp_path / "c.json"), lang="en")
    assert st.listing()[0]["title"] == "Main"
    st.create("_svc", switch=False, cid="_svc")
    assert all(not c["id"].startswith("_") for c in st.listing())
    st.save()
    assert "_svc" not in json.load(open(tmp_path / "c.json"))["chats"]


def test_queue_order_edit_run_now_clear(tmp_path):
    st = C.ChatStore(None)
    other = st.create("B", switch=False)["id"]
    a = st.queue_add("main", "первое", now=1)
    b = st.queue_add(other, "второе", now=2)
    c = st.queue_add("main", "третье", now=3)
    st.queue_edit(c["id"], "третье (правка)")
    st.queue_run_now(c["id"], now=10)
    assert st.queue_next()["text"] == "третье (правка)"
    assert st.queue_next()["id"] == a["id"]
    assert st.queue_next()["id"] == b["id"]
    assert st.queue_next() is None
    st.queue_add("main", "x")
    st.queue_add(other, "y")
    assert st.queue_clear("main") == 1 and st.queue_total() == 1
    x = st.queue_list(other)[0]
    st.queue_remove(x["id"])
    assert st.queue_total() == 0
    with pytest.raises(C.ChatError):
        st.queue_add("main", "  ")
    with pytest.raises(C.ChatError):
        st.queue_remove("nope")


def test_log_per_chat(tmp_path):
    st = C.ChatStore(None)
    b = st.create("B")["id"]
    st.log_add("main", {"role": "user", "text": "a"})
    e = st.log_add(b, {"role": "user", "text": "b"})
    assert [x["text"] for x in st.log_since("main", 0)] == ["a"] and st.log_since(b, 0) == [e]
    assert st.log_since(b, e["n"]) == []


def test_split_requests():
    assert C.split_requests("1. открой калькулятор\n2) сделай снапшот\n- покажи диски") == \
        ["открой калькулятор", "сделай снапшот", "покажи диски"]
    assert C.split_requests("просто вопрос") == ["просто вопрос"]


def test_render_scoped_priority():
    now = time.time()
    hits = [{"id": 1, "ts": now, "kind": "chat", "text": "из другого", "meta": {"chat_id": "b"}},
            {"id": 2, "ts": now, "kind": "note", "text": "из этого", "meta": {"chat_id": "a"}},
            {"id": 3, "ts": now, "kind": "event", "text": "событие ОС", "meta": {}}]
    txt = mm.render_scoped([], hits, "a")
    assert txt.index("Из этого чата раньше") < txt.index("Из других чатов / общая память")
    assert txt.index("из этого") < txt.index("из другого")
    assert len(mm.render_scoped([], hits * 30, "a", max_chars=300)) <= 400
    assert mm.item_chat({"kind": "chat", "meta": {}}) == "main"  # старые записи — «Основной»
    assert [h["id"] for h in mm.scope_sort(hits, "a")] == [2, 1, 3]


# --- aiosd ----------------------------------------------------------------------------------------
class FakeEmb:
    def __init__(self):
        self.down_until = 0

    def embed(self, texts, kind="passage"):
        return [[1.0 if "кот" in t.lower() else 0.0, 1.0 if "пёс" in t.lower() else 0.0, 0.1] for t in texts]


@pytest.fixture()
def daemon(tmp_path, monkeypatch):
    sys.path.insert(0, str(AIOS_LIB))
    spec = importlib.util.spec_from_file_location("aiosd_chats_test", AIOS_LIB / "aiosd.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "RUN", str(tmp_path))
    d = m.Daemon()
    d.mem = mm.MemoryStore(str(tmp_path / "mem.db"), FakeEmb())
    d.model_ok = True
    d.cfg.setdefault("engine", {})["backend"] = "openai"
    d.cfg["engine"]["openai"] = {"model": "free", "context_tokens": 24000, "base_url": "http://127.0.0.1:9/v1"}
    d.remember = lambda kind, text, **meta: d._remember(kind, text, meta)  # синхронно
    d.seen = []

    def fake_complete(msgs, use_tools=True):
        d.seen.append(json.loads(json.dumps(msgs)))
        last = msgs[-1]
        if last["role"] == "user" and "три дела" in last["content"]:
            return {"choices": [{"message": {"content": "", "tool_calls": [{"id": "q1", "type": "function",
                    "function": {"name": "task_queue_add",
                                 "arguments": json.dumps({"items": ["дело два", "дело три"]})}}]}}]}
        return {"choices": [{"message": {"content": "ok: " + str(last.get("content"))[:40]}}]}
    d.complete = fake_complete
    yield d
    sys.path.remove(str(AIOS_LIB))


def test_chats_have_separate_history_and_summary(daemon):
    d = daemon
    assert d.chats.current == "main"
    d.run_turn("main", "у меня кот Барсик")
    b = d.chats.create("Новый чат")["id"]
    d.chat_switch(b)
    d.run_turn(b, "у меня пёс Шарик")
    texts = [m.get("content") or "" for m in d.seen[-1]]
    # к сообщению пользователя дописаны память и текущие сведения о системе — сравниваем начало
    assert any(t.startswith("у меня пёс Шарик") for t in texts)
    assert not any(t.startswith("у меня кот Барсик") for t in texts)  # история B без A
    d.run_turn(b, "а как зовут моего кота?")
    sys_msg = d.seen[-1][0]["content"]
    last = d.seen[-1][-1]["content"]  # память — в последнем сообщении пользователя, не в системном промпте
    assert "Из других чатов / общая память" in last and "Барсик" in last  # общая память — с пометкой
    assert "При противоречии верен текущий чат" in sys_msg
    assert d.chats.get(b)["title"] == "у меня пёс Шарик"  # название по первому сообщению
    d.summary = "выжимка B"
    d.chat_switch("main")
    assert d.summary == "" and d.chats.get(b)["summary"] == "выжимка B"
    assert [e["role"] for e in d.chats.log_since(b, 0)] == ["user", "ai"] * 2
    rows = [i for i in d.mem.recent(10) if i["kind"] == "chat"]
    assert {mm.item_chat(r) for r in rows} == {"main", b}


def test_model_splits_requests_into_queue(daemon):
    d = daemon
    r = d.run_turn("main", "сделай три дела: дело один, дело два, дело три")
    assert r["tool_calls"][0]["tool"] == "task_queue_add"
    assert [i["text"] for i in d.chats.queue_list("main")] == ["дело два", "дело три"]
    assert d.queue_step() and d.queue_step() and not d.queue_step()
    log = [e["text"] for e in d.chats.log_since("main", 0) if e["role"] == "user"]
    assert log[-2:] == ["дело два", "дело три"]
    assert d.chats.queue_total() == 0


def test_queue_waits_for_running_turn(daemon):
    d = daemon
    d.chats.queue_add("main", "потом")
    assert d.turn_lock.acquire(blocking=False)
    try:
        assert not d.queue_step()  # модель занята — очередь ждёт, пункт не теряется
        assert d.chats.queue_total() == 1
        assert d.queue_state()["busy"] is True
    finally:
        d.turn_lock.release()
    assert d.queue_step() and d.chats.queue_total() == 0


def test_memory_search_current_chat_first(daemon):
    d = daemon
    b = d.chats.create("B", switch=False)["id"]
    d._turn_chat = b
    d.run_tool("memory_save", {"text": "кот в чате B"}, confirmed=True)
    d._turn_chat = "main"
    d.run_tool("memory_save", {"text": "кот в основном чате"}, confirmed=True)
    out, _ = d.run_tool("memory_search", {"query": "кот"}, confirmed=False)
    assert out.index("кот в основном чате") < out.index("кот в чате B")
    only, _ = d.run_tool("memory_search", {"query": "кот", "scope": "chat"}, confirmed=False)
    assert "кот в чате B" not in only
    d._turn_chat = None


def test_migration_to_main(daemon):
    d = daemon
    d.mem.add("chat", "Пользователь: привет\nАссистент: здравствуйте", {})
    d.chats_migrate()
    log = d.chats.log_since("main", 0)
    assert [e["text"] for e in log] == ["привет", "здравствуйте"]
    assert d.history[-2:] == [{"role": "user", "content": "привет"}, {"role": "assistant", "content": "здравствуйте"}]
    d.chats_migrate()  # повторно — не дублирует
    assert len(d.chats.log_since("main", 0)) == 2


def test_chats_command(daemon):
    d = daemon
    out = d.command("/chats new Проверка")
    assert "● Проверка" in out
    cid = d.chats.current
    assert "confirm" in d.command(f"/chats delete {cid}") and cid in d.chats.data["chats"]
    d.command("/chats switch Основной")
    assert d.chats.current == "main"
    d.command(f"/chats delete {cid} confirm")
    assert cid not in d.chats.data["chats"]
    d.chats.queue_add("main", "x")
    assert "1. [" in d.command("/chats queue") and "1" in d.command("/chats queue clear")


def test_prune_service_confirms(daemon):
    d = daemon
    d.chats.log_add("main", {"role": "user", "text": "привет", "src": "10.0.0.1", "ts": 50})
    d.chats.log_add("main", {"role": "ai", "text": "здравствуйте", "ts": 51})
    d.chats.log_add("main", {"role": "user", "text": "/confirm abc123", "src": "10.0.0.9", "ts": 100})
    d.chats.log_add("main", {"role": "ai", "text": "Выполнено shell", "ts": 101})
    d.chats.log_add("main", {"role": "user", "text": "/confirm abc999", "src": "10.0.0.1", "ts": 102})
    d.chats.log_add("main", {"role": "ai", "text": "Выполнено (пользователь)", "ts": 103})
    d.history = [{"role": "user", "content": "привет"}, {"role": "assistant", "content": "здравствуйте"},
                 {"role": "user", "content": "(нажата кнопка «Разрешить» для shell {\"cmd\": \"sh /tmp/upd15/go.sh\"})"},
                 {"role": "assistant", "content": "Выполнено shell: ok"}]
    out = d.command("/chats prune-svc main 90 10.0.0.9 upd1[45]")
    assert out == "убрано: из ленты 2, из истории 2"
    assert [e["text"] for e in d.chats.log_since("main", 0)] == ["привет", "здравствуйте", "/confirm abc999",
                                                                 "Выполнено (пользователь)"]
    assert d.history == [{"role": "user", "content": "привет"}, {"role": "assistant", "content": "здравствуйте"}]

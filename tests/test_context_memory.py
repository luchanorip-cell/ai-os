"""полная история диалога + скользящая выжимка, постоянная память (FTS5 + e5), окна Wayland."""
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

from aios import dialog_context as dc
from aios import memory as mm
from aios import wlwindows as ww

ROOT = Path(__file__).resolve().parents[1]
AIOS_LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"


class FakeEmbedder:
    """Детерминированные «эмбеддинги» по словарю синонимов: проверяем слияние ранжирований без сервера."""
    TOPICS = {"calc": ("калькул", "счёт", "считать", "calculator"), "theme": ("тем", "dark", "тёмн"),
              "kb": ("раскладк", "клавиат", "layout")}

    def __init__(self):
        self.down_until = 0

    def embed(self, texts, kind="passage"):
        out = []
        for t in texts:
            low = t.lower()
            out.append([1.0 if any(w in low for w in ws) else 0.0 for ws in self.TOPICS.values()] + [0.1])
        return out


# --- контекст ---------------------------------------------------------------------------------------
def turn(i, n=200):
    return [{"role": "user", "content": f"вопрос {i} " + "x" * n}, {"role": "assistant", "content": f"ответ {i} " + "y" * n}]


def test_split_keeps_everything_when_fits():
    h = turn(1) + turn(2)
    assert dc.split_to_fit(h, 10_000) == ([], h)


def test_split_cuts_whole_turns_from_the_start():
    h = sum((turn(i) for i in range(10)), [])
    dropped, kept = dc.split_to_fit(h, 700)
    assert kept[0]["role"] == "user" and dropped + kept == h
    assert dc.est_tokens(kept) <= 700 and kept[-1] == h[-1]


def test_split_never_leaves_orphan_tool_messages():
    h = [{"role": "user", "content": "a" * 900},
         {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "function": {"name": "pkg_install"}}]},
         {"role": "tool", "content": "z" * 900, "name": "pkg_install"}, {"role": "assistant", "content": "ok"},
         {"role": "user", "content": "дальше"}]
    _, kept = dc.split_to_fit(h, 50)
    assert kept == [h[-1]]


def test_tool_results_stored_short():
    m = dc.compact({"role": "tool", "content": "q" * 5000})
    assert len(m["content"]) < 600 and "сокращено" in m["content"]
    assert dc.compact({"role": "user", "content": "q" * 5000})["content"] == "q" * 5000


def test_extractive_summary_rolls():
    s1 = dc.extractive_summary("", turn(1, 10))
    s2 = dc.extractive_summary(s1, turn(2, 10))
    assert "вопрос 1" in s2 and "вопрос 2" in s2 and len(s2) <= 1500


# --- память -----------------------------------------------------------------------------------------
def test_memory_fts_finds_russian_word_forms(tmp_path):
    st = mm.MemoryStore(str(tmp_path / "m.db"))
    st.add("event", "pkg_install gnome-calculator → установлен Калькулятор")
    st.add("chat", "Пользователь: включи тёмную тему")
    hits = st.search("какой калькулятор мы ставили?")
    assert hits and "Калькулятор" in hits[0]["text"]
    assert st.count() == 2 and mm.fts_query("и в на") == ""


def test_memory_semantic_hybrid(tmp_path):
    st = mm.MemoryStore(str(tmp_path / "m.db"), FakeEmbedder())
    st.add("event", "Установлен gnome-calculator")
    st.add("note", "Пользователь предпочитает dark режим")
    hits = st.search("программа чтобы считать", min_cos=0.5)
    assert hits[0]["text"].startswith("Установлен")   # нашлось без общих слов — по смыслу
    assert st.search("клавиатура", min_cos=0.5) == []


def test_memory_works_without_embed_server(tmp_path):
    st = mm.MemoryStore(str(tmp_path / "m.db"), mm.Embedder("http://127.0.0.1:9/v1/embeddings", timeout=0.5))
    st.add("note", "любимый браузер — Firefox")
    assert st.search("браузер")[0]["text"].endswith("Firefox")


def test_memory_render_and_forget(tmp_path):
    st = mm.MemoryStore(str(tmp_path / "m.db"))
    rid = st.add("note", "x" * 50)
    assert "Воспоминания" in mm.render_memories(st.recent(5))
    assert st.forget(rid) and st.count() == 0


# --- окна ---------------------------------------------------------------------------------------------
LSWT = '''{ "json-output-version": 2, "toplevels": [
  { "identifier": 9cd7de4e, "title": "ИИ-ОС — Ассистент", "app-id": "aios-chat" },
  { "identifier": b591, "title": "Калькулятор", "app-id": "org.gnome.Calculator", "minimized": true } ] }'''


def test_lswt_json_with_unquoted_identifier():
    w = ww.parse_lswt_json(LSWT)
    assert [x["app_id"] for x in w] == ["aios-chat", "org.gnome.Calculator"] and w[1]["minimized"] is True
    assert "2. org.gnome.Calculator — Калькулятор [minimized]" in ww.render(w)


def test_wlrctl_list_and_actions():
    w = ww.parse_wlrctl_list("aios-chat: ИИ-ОС — Ассистент\nfoot: sh\n")
    assert ww.pick(w, "foot")["title"] == "sh" and ww.pick(w, "ассистент")["app_id"] == "aios-chat"
    assert ww.action_argv("close", app_id="foot") == ["wlrctl", "toplevel", "close", "app_id:foot"]
    with pytest.raises(ValueError):
        ww.action_argv("rm -rf", app_id="x")
    with pytest.raises(ValueError):
        ww.action_argv("unfullscreen", app_id="x")  # wlrctl так не умеет
    assert ww.action_plan("unfullscreen", app_id="foot")[1] == ["wtype", "-M", "logo", "-k", "F11", "-m", "logo"]
    assert ww.action_plan("unminimize", app_id="foot") == [["wlrctl", "toplevel", "focus", "app_id:foot"]]
    assert all(a in ww.ACTIONS for a in ("unfullscreen", "unmaximize", "unminimize"))


def test_find_wayland_socket_of_session_user(tmp_path):
    (tmp_path / "run/user/1000").mkdir(parents=True)
    (tmp_path / "run/user/1000/wayland-0").write_text("")
    assert ww.find_wayland(str(tmp_path)) == {"XDG_RUNTIME_DIR": "/run/user/1000", "WAYLAND_DISPLAY": "wayland-0"}
    assert ww.find_wayland(str(tmp_path / "none")) is None


# --- aiosd целиком: модель «помнит» прошлый ход, установка без /confirm, память подмешивается ---------
@pytest.fixture()
def daemon(tmp_path, monkeypatch):
    sys.path.insert(0, str(AIOS_LIB))
    spec = importlib.util.spec_from_file_location("aiosd_under_test", AIOS_LIB / "aiosd.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "RUN", str(tmp_path))
    d = m.Daemon()
    d.mem = mm.MemoryStore(str(tmp_path / "mem.db"), FakeEmbedder())
    d.model_ok = True
    d.cfg.setdefault("engine", {})["backend"] = "openai"
    d.cfg["engine"]["openai"] = {"model": "free", "context_tokens": 24000, "base_url": "http://127.0.0.1:9/v1"}
    d.handlers["pkg_install"] = lambda a: json.dumps({"ok": True, "installed": a["packages"]})
    d.seen = []

    def fake_complete(msgs, use_tools=True):
        d.seen.append(json.loads(json.dumps(msgs)))
        last = msgs[-1]
        if last["role"] == "user" and "установи" in last["content"]:
            return {"choices": [{"message": {"content": "", "tool_calls": [{"id": "c1", "type": "function",
                    "function": {"name": "pkg_install", "arguments": json.dumps({"packages": ["gnome-calculator"]})}}]}}]}
        return {"choices": [{"message": {"content": "ok"}}]}
    d.complete = fake_complete
    return d


def test_second_turn_sees_first_and_install_needs_no_confirm(daemon):
    r1 = daemon.chat("установи калькулятор")
    assert r1["tool_calls"][0]["tool"] == "pkg_install" and "pending" not in r1["tool_calls"][0]
    daemon.chat("где он в меню?")
    msgs = daemon.seen[-1]
    texts = [m.get("content") or "" for m in msgs]
    assert any(t.startswith("установи калькулятор") for t in texts) and any(t.startswith("где он в меню?") for t in texts)
    assert any(m["role"] == "tool" for m in msgs)  # результат инструмента остался в истории


def test_model_switch_keeps_dialog(daemon):
    daemon.chat("меня зовут Антон")
    daemon.set_lang("ru")
    daemon.chat("как меня зовут?")
    assert any((m.get("content") or "").startswith("меня зовут Антон") for m in daemon.seen[-1])


def test_rolling_summary_when_context_full(daemon):
    daemon.cfg["engine"]["openai"]["context_tokens"] = 3000
    daemon.summarize = lambda dropped: "ВЫЖИМКА: " + dc.transcript_text(dropped)[:200]
    for i in range(12):
        daemon.chat(f"реплика {i} " + "слово " * 120)
    last = daemon.seen[-1][-1]["content"]  # выжимка — в последнем сообщении пользователя
    assert "Краткая выжимка начала этого диалога" in last and "ВЫЖИМКА" in last
    assert "ВЫЖИМКА" not in daemon.seen[-1][0]["content"]
    assert dc.est_tokens(daemon.seen[-1][1:]) < 3000


def test_memories_injected_into_new_dialog(daemon):
    daemon._remember("event", "pkg_install gnome-calculator → установлен Калькулятор", {})
    time.sleep(0.01)
    daemon.new_dialog()
    daemon.chat("что за программу для счёта мы ставили?")
    last = daemon.seen[-1][-1]["content"]
    assert "общая память" in last and "gnome-calculator" in last


def test_memory_tools_and_confirm_note(daemon):
    out, _ = daemon.run_tool("memory_save", {"text": "Пользователь любит тёмную тему"}, confirmed=False)
    assert out.startswith("запомнено")
    out, _ = daemon.run_tool("memory_search", {"query": "тёмная тема"}, confirmed=False)
    assert "тёмную тему" in out
    daemon.pending["ab"] = {"tool": "pkg_install", "args": {"packages": ["x"]}, "ts": 0}
    daemon.confirm_run("ab")
    assert "Разрешить" in daemon.history[-2]["content"] and daemon.history[-1]["role"] == "assistant"


def test_memory_count_from_many_threads(tmp_path):
    import threading
    st = mm.MemoryStore(str(tmp_path / "m.db"))
    st.add("note", "первая")
    errors = []

    def worker():
        try:
            for _ in range(200):
                assert st.count() == 1
                st.recent(3)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []


def test_system_prompt_stable_between_turns(daemon, monkeypatch):
    """Кэш префикса llama-server: системный промпт побайтно одинаков между ходами, изменчивое — в последнем
    сообщении пользователя, а прошлые сообщения в истории — ровно такие, какими ушли в модель."""
    g = type(daemon).facts.__globals__  # модуль aiosd загружен из файла и не лежит в sys.modules
    for i, text in enumerate(["первый", "второй", "третий"]):
        monkeypatch.setitem(g, "now_iso", lambda i=i: f"2026-01-01T00:00:0{i}")
        daemon.chat(text)
        last = daemon.seen[-1][-1]
        assert last["role"] == "user" and last["content"].startswith(text)
        assert "Текущие сведения о системе" in last["content"] and f"2026-01-01T00:00:0{i}" in last["content"]
    s1, s2, s3 = daemon.seen[-3:]
    assert s1[0] == s2[0] == s3[0]
    assert "2026-01-01" not in s1[0]["content"]
    assert s2[1] == s1[1] and s3[1:4] == s2[1:4]  # первые ходы сохранены как отправлены
    assert s3[2] == {"role": "assistant", "content": "ok"}

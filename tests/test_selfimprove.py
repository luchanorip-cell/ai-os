"""Саморазвитие (aios.selfimprove): песочница-git, проверки и тесты, снапшот, применение, автооткат, защита."""
import json
import os
import pathlib
import shutil

import pytest

from aios import confirm_policy as cp
from aios import selfimprove as S

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="нет git")


@pytest.fixture()
def env(tmp_path):
    live = {k: tmp_path / "live" / k for k in ("prompts", "tools", "ui")}
    for d in live.values():
        d.mkdir(parents=True)
    (live["ui"] / "panel.py").write_text("X = 1\n")
    (live["prompts"] / "style.md").write_text("Отвечай кратко.\n")
    prot = tmp_path / "owner.py"
    prot.write_text("# защищённый\n")
    si = S.SelfImprove(root=str(tmp_path / "self"), areas={k: str(v) for k, v in live.items()},
                       protected_files=[str(prot)])
    snaps = []

    def snap(label):
        snaps.append(label)
        return {"ok": True, "name": f"snap-{label}"}
    return si, live, prot, snaps, snap


def test_propose_apply_and_rollback(env):
    si, live, _, snaps, snap = env
    r = si.propose("Дополнение к промпту", [{"path": "prompts/style.md", "find": "кратко", "replace": "кратко и вежливо"},
                                             {"path": "prompts/extra.md", "content": "Добавляй в конце 🙂\n"}], "проба")
    assert r["status"] == "proposed" and "+Отвечай кратко и вежливо." in r["diff"]
    assert (live["prompts"] / "style.md").read_text() == "Отвечай кратко.\n"  # система не тронута
    a = si.apply(r["id"], snapshot=snap)
    assert a["status"] == "applied" and snaps == [f"self-{r['id']}"] and a["snapshot"] == f"snap-self-{r['id']}"
    assert (live["prompts"] / "style.md").read_text() == "Отвечай кратко и вежливо.\n"
    assert (live["prompts"] / "extra.md").exists()
    assert "Дополнение к промпту" in si.git("log", "--format=%s", "main")
    with pytest.raises(S.SelfError):
        si.apply(r["id"], snapshot=snap)  # дважды нельзя
    b = si.rollback(r["id"])
    assert b["status"] == "reverted" and (live["prompts"] / "style.md").read_text() == "Отвечай кратко.\n"
    assert not (live["prompts"] / "extra.md").exists()
    assert "откачено" in S.render(si.listing())


def test_failed_checks_block_apply(env):
    si, live, _, snaps, snap = env
    r = si.propose("Сломанный модуль", [{"path": "ui/panel.py", "content": "def (:\n"}])
    assert r["status"] == "tests_failed" and any("ОШИБКА ui/panel.py" in x for x in r["checks"])
    with pytest.raises(S.SelfError):
        si.apply(r["id"], snapshot=snap)
    r = si.propose("Битый json", [{"path": "tools/overrides.json", "content": "{"}])
    assert r["status"] == "tests_failed"
    assert snaps == [] and (live["ui"] / "panel.py").read_text() == "X = 1\n"


def test_auto_rollback_on_post_test_and_health(env):
    si, live, _, _, snap = env
    # тест ветки проверяет уже применённую систему и падает → автооткат
    test = ("import os, sys\nlive = os.environ['AIOS_SELF_LIVE'] == '1'\n"
            "sys.exit(1 if live else 0)\n")
    r = si.propose("Безобидно + падающий тест", [{"path": "ui/panel.py", "content": "X = 2\n"},
                                                 {"path": "tests/check.py", "content": test}])
    assert r["status"] == "proposed"
    a = si.apply(r["id"], snapshot=snap)
    assert a["status"] == "rolled_back" and "check.py" in a["note"]
    assert (live["ui"] / "panel.py").read_text() == "X = 1\n"
    # проверка «живости» сервиса не прошла → автооткат, новый файл убран
    r = si.propose("Новый файл", [{"path": "ui/new.py", "content": "Y = 1\n"}])
    a = si.apply(r["id"], snapshot=snap, health=lambda files: (False, "панель упала"))
    assert a["status"] == "rolled_back" and "панель упала" in a["note"] and not (live["ui"] / "new.py").exists()


def test_stop_rolls_back(env):
    si, live, _, _, snap = env
    r = si.propose("Два файла", [{"path": "ui/panel.py", "content": "X = 3\n"}, {"path": "ui/b.py", "content": "B=1\n"}])
    calls = []

    def cancel():
        calls.append(1)
        if len(calls) >= 2:  # «стоп» после первого записанного файла
            raise S.Stopped()
    a = si.apply(r["id"], snapshot=snap, cancel_check=cancel)
    assert a["status"] == "rolled_back" and "остановлено" in a["note"]
    assert (live["ui"] / "panel.py").read_text() == "X = 1\n" and not (live["ui"] / "b.py").exists()


def test_protected(env):
    si, live, prot, snaps, snap = env
    for bad in ("owner.py", "ui/owner.py", "ui/x/confirm_policy.py", "prompts/../../etc/passwd", "/etc/shadow",
                "tools/handlers.py", "ui/selfimprove.py", "ui/.git/config", "prompts/owner_word.json"):
        with pytest.raises(S.SelfError):
            si.propose("плохо", [{"path": bad, "content": "x"}])
    r = si.propose("ок", [{"path": "prompts/a.md", "content": "a\n"}])
    prot.write_text("# подменён\n")  # защищённый файл изменён после запуска — применять нельзя
    with pytest.raises(S.SelfError, match="защищённые"):
        si.apply(r["id"], snapshot=snap)
    assert snaps == [] and si.get(r["id"])["status"] == "refused"


def test_no_snapshot_no_apply(env):
    si, live, _, _, _ = env
    r = si.propose("ок", [{"path": "prompts/a.md", "content": "a\n"}])
    with pytest.raises(S.SelfError, match="снапшот"):
        si.apply(r["id"], snapshot=lambda label: {"ok": False, "error": "нет btrfs"})
    assert not (live["prompts"] / "a.md").exists()


def test_policy():
    assert not cp.decide("self_improve_propose", {}, "careful")["confirm"]
    for lvl in cp.LEVELS:
        d = cp.decide("self_improve_apply", {"id": "abcdef"}, lvl, risk="dangerous")
        assert d["confirm"] and d["snapshot"]
    d = cp.decide("self_improve_apply", {"id": "abcdef"}, "careful", risk="dangerous", owner=True)
    assert not d["confirm"] and d["snapshot"] and "владельц" in d["reason"]
    assert cp.decide("shell", {"cmd": "rm -rf /tmp/x"}, "normal", owner=True)["confirm"] is False
    assert cp.decide("files_read", {"path": "/x"}, "normal", risk="safe")["snapshot"] is False

"""Пузыри узкой панели чата: длинные слова без пробелов получают точки переноса (U+200B)."""
import ast
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "scripts/desktop/files/usr/lib/aios-desktop/chat.py"


def _soft_break():
    tree = ast.parse(SRC.read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "soft_break")
    ns = {"re": re}
    exec(compile(ast.Module([fn], []), str(SRC), "exec"), ns)
    return ns["soft_break"]


def test_long_token_gets_breaks():
    sb = _soft_break()
    tok = '{"aios-20261129-125835-apk-after","aios-20261129-130459-tool-shell"}' * 3
    out = sb("snapshots: " + tok, 48)
    assert out.replace("\u200b", "") == "snapshots: " + tok
    assert all(len(p) <= 48 for w in out.split() for p in w.split("\u200b"))


def test_normal_text_untouched():
    sb = _soft_break()
    t = "Нажми клавишу SUPER (клавиша Windows) через gui_input, чтобы открыть меню Пуск"
    assert sb(t) == t


def test_panel_uses_narrow_bubbles():
    s = SRC.read_text()
    assert "self.bubble_w = 270 if compact else 660" in s
    assert s.count("max_w=self.bubble_w") >= 4

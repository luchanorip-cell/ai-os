"""Рабочий стол кнопки чата/настроек не шлют служебные команды в общую ленту, .desktop корректны."""
import ast
import configparser
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
DESK = ROOT / "scripts/desktop/files"
LIB = DESK / "usr/lib/aios-desktop"


def _chat_calls(path):
    """Все вызовы K.api("/chat", {"message": <const>}) с константным текстом."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and node.args[0].value == "/chat" and len(node.args) > 1 and isinstance(node.args[1], ast.Dict):
            for k, v in zip(node.args[1].keys, node.args[1].values):
                if isinstance(k, ast.Constant) and k.value == "message" and isinstance(v, ast.Constant):
                    out.append(v.value)
    return out


def test_settings_and_chat_do_not_post_layout_or_reset_to_chat():
    # баг: «Модель» в чате открывала настройки, а они слали /layout list в /chat — команда появлялась в ленте
    for f in ("settings.py", "chat.py"):
        msgs = _chat_calls(LIB / f)
        assert not [m for m in msgs if m.startswith(("/layout", "/reset"))], (f, msgs)
    src = (LIB / "settings.py").read_text(encoding="utf-8")
    assert '"/api/layout"' in src
    assert '"/api/reset"' in (LIB / "chat.py").read_text(encoding="utf-8")
    assert "/api/layout" in (DESK / "usr/bin/aios-layout").read_text(encoding="utf-8")


def test_chat_buttons_connected_once():
    src = (LIB / "chat.py").read_text(encoding="utf-8")
    for btn in ("b_new", "b_model", "b_lang", "b_send"):
        assert len(re.findall(rf"self\.{btn}\.clicked\.connect", src)) == 1, btn


def test_aiosd_has_layout_and_reset_endpoints():
    src = (ROOT / "scripts/build-image/rootfs/usr/lib/aios/aiosd.py").read_text(encoding="utf-8")
    assert 'path == "/api/layout"' in src and 'path == "/api/reset"' in src and 'path == "/api/power"' in src


def test_desktop_entries_valid_and_no_file_uri_links():
    for f in sorted((DESK / "usr/share/applications").glob("*.desktop")):
        cp = configparser.RawConfigParser(strict=False)
        cp.optionxform = str
        cp.read(f, encoding="utf-8")
        e = cp["Desktop Entry"]
        assert e.get("Type") == "Application", f
        assert e.get("Name") and e.get("Exec") and e.get("Icon"), f
        assert "'" not in e["Exec"] and "$" not in e["Exec"], f"{f}: Exec с кавычками/$ отвергает GLib"
        assert "computer:" not in e["Exec"], f"{f}: computer:// требует gvfs"
    setup = (LIB / "setup.py").read_text(encoding="utf-8")
    # libfm-qt не открывает Type=Link с URL=file:///…desktop («Неверный файл .desktop») — нужен путь
    assert 'url = f"{APPS}/{name}.desktop"' in setup

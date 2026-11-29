"""«Открой X»: app_launch (поиск по .desktop, запуск в сеансе, ожидание окна), клавиши wtype, политика."""
import pathlib
import sys

import pytest

from aios import applaunch as A
from aios import confirm_policy, wlwindows

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"

WRITER = """[Desktop Entry]
Type=Application
Name=LibreOffice Writer
GenericName=Word Processor
GenericName[ru]=Текстовый процессор
Exec=libreoffice --writer %U
StartupWMClass=libreoffice-writer
Categories=Office;WordProcessor;
Keywords=Text;Letter;Document;Microsoft Word;docx;
"""
START = """[Desktop Entry]
Type=Application
Name=LibreOffice
GenericName=Office
Exec=libreoffice %U
StartupWMClass=libreoffice-startcenter
Categories=Office;
"""
CALC = "[Desktop Entry]\nType=Application\nName=LibreOffice Calc\nGenericName=Spreadsheet\nExec=libreoffice --calc %U\n" \
       "Keywords=Excel;\n"
TERM = "[Desktop Entry]\nType=Application\nName=QTerminal\nName[ru]=Терминал\nGenericName=Terminal emulator\n" \
       "Exec=qterminal\nCategories=System;TerminalEmulator;\n"
GALC = "[Desktop Entry]\nType=Application\nName=Galculator\nExec=galculator\nCategories=Utility;Calculator;\n"
HIDDEN = "[Desktop Entry]\nType=Application\nName=Secret\nExec=secret\nNoDisplay=true\n"


@pytest.fixture
def root(tmp_path):
    d = tmp_path / "usr/share/applications"
    d.mkdir(parents=True)
    for name, text in (("libreoffice-writer", WRITER), ("libreoffice-startcenter", START), ("libreoffice-calc", CALC),
                       ("qterminal", TERM), ("galculator", GALC), ("secret", HIDDEN)):
        (d / f"{name}.desktop").write_text(text, encoding="utf-8")
    loc = tmp_path / "usr/local/share/applications"
    loc.mkdir(parents=True)
    (loc / "qterminal.desktop").write_text(TERM.replace("Name[ru]=Терминал", "Name[ru]=Терминал ИИ-ОС"), encoding="utf-8")
    return tmp_path


def top(q, apps):
    hits = A.find(q, apps)
    return hits[0][0] if hits else None


def test_scan_hidden_and_priority(root):
    apps = A.scan(str(root))
    assert "secret" not in apps
    assert apps["qterminal"]["name_ru"] == "Терминал ИИ-ОС"


@pytest.mark.parametrize("q,expect", [
    ("либр офис", "libreoffice-startcenter"), ("либреофис", "libreoffice-startcenter"),
    ("открой LibreOffice Writer", "libreoffice-writer"), ("Открой, пожалуйста, ворд", "libreoffice-writer"),
    ("writer", "libreoffice-writer"), ("текстовый процессор", "libreoffice-writer"), ("эксель", "libreoffice-calc"),
    ("запусти терминал", "qterminal"), ("калькулятор", "galculator"), ("libre office", "libreoffice-startcenter"),
    ("libreoffice-writer", "libreoffice-writer"),
])
def test_fuzzy_find_ru_en(root, q, expect):
    assert top(q, A.scan(str(root))) == expect


def test_unknown_app_and_package_hint(root):
    apps = A.scan(str(root))
    assert A.find("фотошоп для котиков xyz", apps) == []
    assert A.package_hint("открой либр офис") == "libreoffice"
    assert A.package_hint("браузер") == "firefox"
    assert A.package_hint("LibreOffice Writer") == "libreoffice-writer"
    assert A.package_hint("открой ворд") == "libreoffice-writer"
    assert A.package_hint("эксель") == "libreoffice-calc"


def test_exec_argv_target_and_field_codes(root):
    apps = A.scan(str(root))
    w = apps["libreoffice-writer"]
    assert A.exec_argv(w) == ["libreoffice", "--writer"]
    assert A.exec_argv(w, "/home/u/a.odt") == ["libreoffice", "--writer", "/home/u/a.odt"]
    assert A.exec_argv(apps["qterminal"], "/home/u") == ["qterminal", "/home/u"]
    assert A.exec_argv({"exec": "htop", "terminal": True}) == ["qterminal", "-e", "htop"]
    assert A.exec_argv({"exec": "app --name %c --icon %i %%x"}) == ["app", "--name", "--icon", "%x"]
    with pytest.raises(A.LaunchError):
        A.exec_argv({"exec": "'broken"})


def test_session_env_keeps_session_and_ui_lang():
    raw = b"WAYLAND_DISPLAY=wayland-0\0XDG_RUNTIME_DIR=/run/user/1000\0LANG=en_US.UTF-8\0SECRET_TOKEN=x\0HOME=/home/u\0"
    env = A.session_env(A.parse_environ(raw), lang="ru", user="u")
    assert env["WAYLAND_DISPLAY"] == "wayland-0" and env["XDG_RUNTIME_DIR"] == "/run/user/1000"
    assert env["LANG"] == "ru_RU.UTF-8" and env["LANGUAGE"].startswith("ru")
    assert "SECRET_TOKEN" not in env and env["USER"] == "u" and "PATH" in env


def test_window_matching_and_new_windows(root):
    apps = A.scan(str(root))
    w = apps["libreoffice-writer"]
    assert A.window_matches({"app_id": "libreoffice-writer", "title": "Без имени 1"}, "libreoffice-writer", w)
    assert A.window_matches({"app_id": "soffice", "title": "LibreOffice"}, "libreoffice-writer", w)
    assert not A.window_matches({"app_id": "qterminal", "title": "u@aios"}, "libreoffice-writer", w)
    before = [{"id": "1", "app_id": "aios-chat", "title": "ИИ-ОС"}]
    after = before + [{"id": "2", "app_id": "libreoffice-writer", "title": "Документ"}]
    assert A.new_windows(before, after) == [after[1]]


@pytest.mark.parametrize("combo,argv", [
    ("SUPER", ["wtype", "-k", "Super_L"]), ("Win", ["wtype", "-k", "Super_L"]),
    ("Super+E", ["wtype", "-M", "logo", "-k", "e", "-m", "logo"]),
    ("ctrl+alt+t", ["wtype", "-M", "ctrl", "-M", "alt", "-k", "t", "-m", "alt", "-m", "ctrl"]),
    ("alt+F4", ["wtype", "-M", "alt", "-k", "F4", "-m", "alt"]), ("Enter", ["wtype", "-k", "Return"]),
    ("Escape", ["wtype", "-k", "Escape"]), ("super + space", ["wtype", "-M", "logo", "-k", "space", "-m", "logo"]),
])
def test_key_argv(combo, argv):
    assert wlwindows.key_argv(combo) == argv


@pytest.mark.parametrize("bad", ["", "foo+e", "Ctrl+@@"])
def test_key_argv_errors(bad):
    with pytest.raises(ValueError):
        wlwindows.key_argv(bad)


def test_policy_app_launch_without_confirmation():
    for level in ("normal", "minimal"):
        d = confirm_policy.decide("app_launch", {"app": "либр офис"}, level, risk="moderate")
        assert d["confirm"] is False and d["snapshot"] is False
    assert confirm_policy.decide("app_launch", {"app": "x"}, "careful", risk="moderate")["confirm"] is True


class FakeDaemon:
    def __init__(self, root):
        self.root = str(root)

    def sysroot(self):
        return self.root

    def lang(self):
        return "ru"


class FakeProc:
    pid, returncode = 4242, None

    def poll(self):
        return None


def _handlers(root, monkeypatch, windows_seq):
    sys.path.insert(0, str(LIB))
    try:
        import aiosd_tools
    finally:
        sys.path.remove(str(LIB))
    h = aiosd_tools.Handlers(FakeDaemon(root))
    seq = iter(windows_seq)
    last = {"w": []}

    def windows():
        last["w"] = next(seq, last["w"])
        return last["w"]
    spawned = []
    monkeypatch.setattr(h, "windows", windows)
    monkeypatch.setattr(h, "spawn", lambda argv, label: spawned.append((argv, label)) or FakeProc())
    monkeypatch.setattr(aiosd_tools.time, "sleep", lambda s: None)
    return h, spawned, aiosd_tools


def test_registry_and_handler_launch(root, monkeypatch):
    chat = [{"id": "1", "app_id": "aios-chat", "title": "ИИ-ОС"}]
    writer = chat + [{"id": "2", "app_id": "libreoffice-writer", "title": "Без имени 1 — LibreOffice Writer"}]
    h, spawned, mod = _handlers(root, monkeypatch, [chat, chat, writer])
    reg = mod.build_registry()
    assert reg.get("app_launch")["category"] == "gui" and reg.get("app_list")["risk"] == "safe"
    out = h.do_app_launch({"app": "либр офис writer", "wait": 10})
    assert out.startswith("открыто:") and "libreoffice-writer" in out
    assert spawned == [(["libreoffice", "--writer"], "libreoffice-writer")]


def test_handler_not_installed_suggests_package(root, monkeypatch):
    h, spawned, _ = _handlers(root, monkeypatch, [[]])
    out = h.do_app_launch({"app": "гимп", "wait": 5})
    assert "не найдено" in out and "pkg_install" in out and not spawned


def test_handler_installed_after_pkg_install_found_immediately(root, monkeypatch):
    h, spawned, _ = _handlers(root, monkeypatch, [[], [{"id": "9", "app_id": "gimp", "title": "GNU Image"}]])
    assert "не найдено" in h.do_app_launch({"app": "gimp", "wait": 5})
    (root / "usr/share/applications/gimp.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=GNU Image Manipulation Program\nGenericName=Image Editor\n"
        "Exec=gimp %U\nStartupWMClass=gimp\n", encoding="utf-8")
    out = h.do_app_launch({"app": "gimp", "wait": 5})
    assert out.startswith("открыто:") and spawned[-1][0] == ["gimp"]


def test_handler_target_url_xdg_open(root, monkeypatch):
    h, spawned, _ = _handlers(root, monkeypatch, [[], [{"id": "3", "app_id": "firefox", "title": "Example"}]])
    out = h.do_app_launch({"target": "https://example.org", "wait": 5})
    assert spawned[0][0] == ["xdg-open", "https://example.org"] and "открыто" in out
    assert "ошибка" in h.do_app_launch({"target": "relative/file.txt"})


def test_handler_key_uses_key_argv(root, monkeypatch):
    h, _, _ = _handlers(root, monkeypatch, [[]])
    calls = []

    class P:
        returncode = 0
        stderr = b""
    monkeypatch.setattr(h, "_wl", lambda argv: calls.append(argv) or P())
    assert h.do_gui_input({"action": "key", "key": "SUPER"}) == "ок"
    assert calls[-1] == ["wtype", "-k", "Super_L"]
    assert h.do_gui_input({"action": "key", "key": "foo+x"}).startswith("ошибка")


def test_prompt_and_core_tools_mention_app_launch():
    src = (LIB / "aiosd.py").read_text(encoding="utf-8")
    assert '"app_launch", "app_list")' in src and "app_launch(app=" in src


def test_scan_follows_absolute_symlinks_inside_sysroot(tmp_path):
    """Баг в ВМ: .desktop LibreOffice — абсолютный симлинк; из aiosd он вёл мимо sysroot, Writer «не установлен»."""
    xdg = tmp_path / "usr/lib/libreoffice/share/xdg"
    xdg.mkdir(parents=True)
    (xdg / "writer.desktop").write_text(WRITER, encoding="utf-8")
    apps_dir = tmp_path / "usr/share/applications"
    apps_dir.mkdir(parents=True)
    (apps_dir / "libreoffice-writer.desktop").symlink_to("/usr/lib/libreoffice/share/xdg/writer.desktop")
    (apps_dir / "rel.desktop").symlink_to("../../lib/libreoffice/share/xdg/writer.desktop")
    (apps_dir / "loop.desktop").symlink_to("/usr/share/applications/loop.desktop")
    apps = A.scan(str(tmp_path))
    assert set(apps) == {"libreoffice-writer", "rel"}
    assert top("либр офис writer", apps) == "libreoffice-writer"


def test_merge_child_env_takes_display_from_panel():
    labwc = {"WAYLAND_DISPLAY": "wayland-0", "XDG_RUNTIME_DIR": "/run/user/1000"}
    panel = {"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-9", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/x"}
    env = A.merge_child_env(labwc, [{}, panel])
    assert env["DISPLAY"] == ":1"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"  # своё значение композитора важнее
    assert env["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/x"
    assert "DISPLAY" not in labwc
    assert A.session_env(env, lang="ru")["DISPLAY"] == ":1"


def test_xwayland_display_from_cmdline():
    assert A.xwayland_display(b"Xwayland\0:1\0-rootless\0-core\0-listenfd\x0012") == ":1"
    assert A.xwayland_display("Xwayland :12 -rootless") == ":12"
    assert A.xwayland_display(b"Xwayland\0-rootless") == ""


NET_UNIX = """Num       RefCount Protocol Flags    Type St Inode Path
0000000000000000: 00000002 00000000 00010000 0001 01 4711 /tmp/.X11-unix/X0
0000000000000000: 00000002 00000000 00010000 0001 01 4712 @/tmp/.X11-unix/X0
0000000000000000: 00000002 00000000 00010000 0001 01 3999 /tmp/.X11-unix/X2
0000000000000000: 00000002 00000000 00010000 0001 01 5000 /run/user/1000/wayland-0
"""


def test_x_display_from_labwc_sockets():
    assert A.x_display_from_sockets(NET_UNIX, ["/dev/null", "socket:[5000]", "socket:[4712]"]) == ":0"
    assert A.x_display_from_sockets(NET_UNIX, ["socket:[5000]"]) == ""
    assert A.x_display_from_sockets("", []) == ""

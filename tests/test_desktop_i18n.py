"""Русификация всего рабочего стола: общий словарь, окружение сеанса, меню labwc, смена языка без перезагрузки."""
import ast
import importlib.util
import os
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/desktop/files/usr/lib/aios-desktop"
BIN = ROOT / "scripts/desktop/files/usr/bin"
sys.path.insert(0, str(LIB))

import i18n  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


setup = _load("aios_setup_i18n", LIB / "setup.py")
langswitch = _load("aios_langswitch", LIB / "langswitch.py")


def _tx_keys(path, name="TX"):
    """Ключи словарей TX = {"ru": dict(...)|{...}, "en": ...} без импорта PySide6."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            out = {}
            for k, v in zip(node.value.keys, node.value.values):
                out[k.value] = {kw.arg for kw in v.keywords} if isinstance(v, ast.Call) else \
                    {kk.value for kk in v.keys}
            return out
    raise AssertionError(f"{name} not in {path}")


def test_strings_have_both_languages():
    ru, en = i18n.table("ru"), i18n.table("en")
    assert set(ru) == set(en) and ru
    assert all(ru[k] and en[k] for k in ru)
    assert i18n.tr("close", "ru") != i18n.tr("close", "en")


def test_own_window_dicts_have_same_keys_ru_en():
    for f in ("chat.py", "settings.py", "startmenu.py"):
        tx = _tx_keys(LIB / f)
        assert tx["ru"] and tx["ru"] == tx["en"], f


def test_norm_and_locale_env():
    assert i18n.norm("en_US.UTF-8") == "en" and i18n.norm("ru") == "ru" and i18n.norm(None) == "ru"
    env = i18n.locale_env("ru")
    assert env["LANG"] == "ru_RU.UTF-8" and env["LC_ALL"] == "ru_RU.UTF-8" and env["LANGUAGE"].startswith("ru")
    assert i18n.parse_env_file(i18n.env_file_text("en"))["LANG"] == "en_US.UTF-8"


def test_labwc_menu_xml_valid_and_translated():
    ru = ET.fromstring(i18n.labwc_menu_xml("ru"))
    en = ET.fromstring(i18n.labwc_menu_xml("en"))
    ids = lambda r: {m.get("id") for m in r.iter("menu")}  # noqa: E731
    assert {"root-menu", "client-menu"} <= ids(ru) and ids(ru) == ids(en)
    labels_ru = {i.get("label") for i in ru.iter("item")}
    labels_en = {i.get("label") for i in en.iter("item")}
    assert i18n.tr("close", "ru") in labels_ru and i18n.tr("close", "en") in labels_en
    cmds = [a.get("command") for a in ru.iter("action") if a.get("name") == "Execute"]
    assert cmds and all(c.startswith("aios-run ") for c in cmds)


def test_setup_keybinds_use_aios_run_and_stamp_keeps_user_files():
    rc = ET.fromstring(setup.labwc_rc("W-space"))
    cmds = [k.find("action").get("command") for k in rc.iter("keybind") if k.find("action").get("name") == "Execute"]
    assert cmds and all(c.startswith("aios-run ") for c in cmds)
    # смена языка не считается новой версией: управляемые файлы (панель, ярлыки) не перезаписываются
    assert setup.stamp_version(setup.DESKTOP_VERSION + "ru") == setup.DESKTOP_VERSION
    assert setup.stamp_version(setup.DESKTOP_VERSION + "en") == setup.DESKTOP_VERSION


def test_set_ini_key_replaces_or_adds():
    t = "[General]\na=1\nlanguage=en_US\n\n[Qt]\nb=2\n"
    out = setup.set_ini_key(t, "General", "language", "ru_RU")
    assert "language=ru_RU" in out and "language=en_US" not in out and "b=2" in out
    out2 = setup.set_ini_key("[Qt]\nb=2\n", "General", "language", "ru_RU")
    assert "[General]" in out2 and "language=ru_RU" in out2


def test_aios_run_applies_locale_env(tmp_path):
    (tmp_path / ".config/aios").mkdir(parents=True)
    (tmp_path / ".config/aios/locale.env").write_text(i18n.env_file_text("ru"))
    out = subprocess.run(["sh", str(BIN / "aios-run"), "sh", "-c", "echo $LANG $LANGUAGE"], capture_output=True,
                         text=True, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})
    assert out.stdout.split()[0] == "ru_RU.UTF-8" and out.stdout.split()[1].startswith("ru")
    assert os.access(BIN / "aios-run", os.X_OK)


def test_langswitch_env_and_restart_script():
    raw = b"WAYLAND_DISPLAY=wayland-0\0LANG=en_US.UTF-8\0DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus\0SECRET=x\0"
    env = langswitch.session_env(langswitch.parse_environ(raw), "ru")
    assert env["LANG"] == "ru_RU.UTF-8" and env["WAYLAND_DISPLAY"] == "wayland-0" and "SECRET" not in env
    sh = langswitch.restart_script(env)
    for part in ("pkill -u \"$(id -u)\" -x lxqt-panel", "-x pcmanfm-qt", "-f /usr/lib/aios-desktop/askbar.py",
                 "setsid sh -c 'lxqt-panel", "export LANG='ru_RU.UTF-8'"):
        assert part in sh, part
    assert "rm " not in sh


def test_aiosd_set_lang_triggers_langswitch():
    src = (ROOT / "scripts/build-image/rootfs/usr/lib/aios/aiosd.py").read_text(encoding="utf-8")
    assert "self.lang_switch_desktop(code)" in src and '"/usr/lib/aios-desktop/langswitch.py"' in src


def test_translation_packages_listed():
    pk = (ROOT / "scripts/desktop/packages.txt").read_text().split()
    for p in ("labwc-lang", "lxqt-session-lang", "musl-locales", "musl-locales-lang", "lxqt-panel-lang",
              "pcmanfm-qt-lang", "qt6-qttranslations"):
        assert p in pk, p


def test_langswitch_keeps_display_from_xwayland(tmp_path):
    import os
    p = tmp_path / "77"
    p.mkdir()
    (p / "comm").write_text("Xwayland\n")
    (p / "cmdline").write_bytes(b"Xwayland\0:1\0-rootless\0")
    assert langswitch.xwayland_display(os.getuid(), str(tmp_path)) == ":1"
    assert langswitch.xwayland_display(os.getuid() + 1, str(tmp_path)) == ""
    env = langswitch.session_env({"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0"}, "en")
    assert env["DISPLAY"] == ":1"


def test_langswitch_socket_display(tmp_path):
    import os
    d = tmp_path / "5"
    (d / "net").mkdir(parents=True)
    (d / "fd").mkdir()
    (d / "net" / "unix").write_text("Num RefCount Protocol Flags Type St Inode Path\n"
                                    "0: 2 0 10000 1 1 777 /tmp/.X11-unix/X3\n")
    os.symlink("socket:[777]", d / "fd" / "9")
    assert langswitch.socket_display(5, str(tmp_path)) == ":3"

"""Оболочка рабочего стола: панель ассистента, строка ввода, «Пуск», настройки, иконки."""
import ast
import importlib.util
import os
import pathlib
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/desktop/files/usr/lib/aios-desktop"
BIN = ROOT / "scripts/desktop/files/usr/bin"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(ROOT / "scripts/desktop"))

import appindex  # noqa: E402
import askbar_logic as AB  # noqa: E402
import settings_model as SMOD  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


setup = _load("aios_setup", LIB / "setup.py")


def test_labwc_rc_has_shell_rules_and_keys():
    rc = setup.labwc_rc("W-space")
    root = ET.fromstring(rc)
    binds = {k.get("key"): k for k in root.iter("keybind")}
    cmd = lambda k: binds[k].find("action").get("command").removeprefix("aios-run ")  # noqa: E731
    assert cmd("W-space") == "aios-chat --panel --toggle"
    assert cmd("W-c") == "aios-chat --toggle"
    assert cmd("W-s") == "aios-start" and cmd("W-slash") == "aios-askbar"
    assert binds["Super_L"].get("onRelease") == "yes" and cmd("Super_L") == "aios-start"
    rules = {r.get("identifier"): r for r in root.iter("windowRule")}
    for ident in ("aios-panel", "aios-askbar", "aios-start"):
        r = rules[ident]
        assert r.get("serverDecoration") == "no" and r.get("skipTaskbar") == "yes", ident
    acts = [(a.get("name"), a.get("direction")) for a in rules["aios-panel"].iter("action")]
    assert ("MoveToEdge", "right") in acts and ("ToggleAlwaysOnTop", None) in acts
    assert ("ToggleAlwaysOnBottom", None) in [(a.get("name"), a.get("direction")) for a in rules["aios-askbar"]]
    assert rules["aios-power"].get("skipTaskbar") == "yes"


def test_panel_uses_start_menu_instead_of_fancymenu():
    conf = setup.panel_conf(setup.T["ru"], "ru")
    assert "fancymenu" not in conf
    assert "plugins=startmenu," in conf and "click=aios-start" in conf


def test_desktop_version_bumped_and_autostart_shell():
    assert setup.DESKTOP_VERSION == "9" or setup.DESKTOP_VERSION.startswith("9")
    src = (LIB / "setup.py").read_text(encoding="utf-8")
    assert "aios-chat --panel --background" in src and "aios-askbar" in src


def test_wrappers_exist_and_executable():
    for name, target in (("aios-askbar", "askbar.py"), ("aios-start", "startmenu.py")):
        p = BIN / name
        assert os.access(p, os.X_OK), name
        assert f"/usr/lib/aios-desktop/{target}" in p.read_text()
        ast.parse((LIB / target).read_text(encoding="utf-8"))


def _desktop(d, name, body):
    (d / f"{name}.desktop").write_text("[Desktop Entry]\nType=Application\n" + body, encoding="utf-8")


def test_appindex_priority_hidden_and_askbar_format(tmp_path):
    hi, lo = tmp_path / "local", tmp_path / "usr"
    hi.mkdir()
    lo.mkdir()
    _desktop(hi, "calc", "Name=Calculator\nName[ru]=Калькулятор\nExec=galculator %U\nIcon=calc\nCategories=Utility;\n")
    _desktop(lo, "calc", "Name=Old\nExec=old\n")
    _desktop(hi, "hidden", "Name=Hidden\nExec=x\nNoDisplay=true\n")
    _desktop(lo, "hidden", "Name=Pkg\nExec=pkg\n")
    _desktop(lo, "term", "Name=Htop\nExec=htop\nTerminal=true\nCategories=System;\n")
    apps = appindex.load_apps("ru", dirs=(str(hi), str(lo)))
    assert set(apps) == {"calc", "term"}  # скрытое в верхнем каталоге перекрывает пакетное
    assert apps["calc"]["name"] == "Калькулятор"
    assert appindex.argv(apps["calc"]) == ["galculator"]
    assert appindex.argv(apps["term"]) == ["qterminal", "-e", "htop"]
    ids = AB.match_apps("калькулятор", appindex.for_askbar(apps))
    assert ids and ids[0] == "calc"
    # поиск на обоих языках (баг в ВМ: «term» в русском меню ничего не находил)
    import start_menu_model as SMM
    assert SMM.search("calcul", apps) == ["calc"] and SMM.search("кальк", apps) == ["calc"]
    assert AB.match_apps("calculator", appindex.for_askbar(apps))[0] == "calc"


def _search_pages():
    """search_pages из settings.py без PySide6: исполняем только нужные определения."""
    tree = ast.parse((LIB / "settings.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if (isinstance(n, ast.Assign) and any(
        getattr(t, "id", None) in ("SM_TO_PAGE", "EXTRA_PAGES") for t in n.targets))
        or (isinstance(n, ast.FunctionDef) and n.name == "search_pages")
        or (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript))]
    ns = {"SM": SMOD}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "settings_part", "exec"), ns)
    return ns["search_pages"]


def test_settings_search_maps_registry_to_pages():
    sp = _search_pages()
    assert sp("обои")[0] == "look"
    assert "lang" in sp("русский")
    assert isinstance(sp(""), list)
    src = (LIB / "settings.py").read_text(encoding="utf-8")
    assert "SM.about_info(" in src


def test_chat_panel_mode_uses_panel_geometry():
    src = (LIB / "chat.py").read_text(encoding="utf-8")
    assert "PL.panel_geometry(" in src and '"aios-panel"' in src and "FramelessWindowHint" in src


def test_make_icon_theme(tmp_path):
    mk = _load("mkicons", ROOT / "scripts/desktop/tools/make-icon-theme.py")
    src = tmp_path / "usr/share/icons/Papirus/48x48/places"
    src.mkdir(parents=True)
    (src / "folder-blue.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
                                         '<rect style="fill:#5294e2" width="4" height="4"/>'
                                         '<rect style="fill:#4877b1" width="4" height="4"/></svg>')
    (src / "folder.svg").symlink_to("folder-blue.svg")
    (src / "folder-red.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
                                        '<rect style="fill:#e25252"/></svg>')
    (src / "bad.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
                                 '<script>x</script><rect style="fill:#5294e2"/></svg>')
    out = tmp_path / "AIOS"
    st = mk.build(str(tmp_path), str(out))
    assert st == {"written": 2, "skipped": 1, "rejected": 1}
    txt = (out / "scalable/places/folder.svg").read_text()
    assert "#6366f1" in txt and "#4f46e5" in txt and "#5294e2" not in txt and 'viewBox="0 0 48 48"' in txt
    idx = (out / "index.theme").read_text(encoding="utf-8")
    assert "Inherits=Papirus-Dark,hicolor" in idx and "Name=AIOS" in idx
    assert not (out / "scalable/places/bad.svg").exists()

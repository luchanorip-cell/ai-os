"""Ни ярлык, ни пункт проводника не ведут на схемы gvfs (computer:///, network:///) — gvfs в ИИ-ОС нет."""
import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DESK = ROOT / "scripts/desktop/files"
SCHEMES = ("computer:", "network:", "smb:", "mtp:")


def _setup():
    sys.path.insert(0, str(DESK / "usr/lib/aios-desktop"))
    try:
        spec = importlib.util.spec_from_file_location("aios_setup", DESK / "usr/lib/aios-desktop/setup.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        sys.path.pop(0)


def test_shipped_files_have_no_gvfs_links():
    for p in DESK.rglob("*"):
        if p.is_file() and p.suffix in (".desktop", ".conf", ".xml", ".list", ".ini"):
            text = p.read_text(errors="replace")
            assert not any(f"{s}///" in text for s in SCHEMES), p


def test_setup_places_disabled():
    src = (DESK / "usr/lib/aios-desktop/setup.py").read_text()
    assert "PlacesComputer=false" in src and "PlacesNetwork=false" in src
    assert "PlacesComputer=true" not in src and "PlacesNetwork=true" not in src


def test_fix_unsupported(tmp_path):
    m = _setup()
    home = tmp_path
    conf = home / ".config/pcmanfm-qt/lxqt/settings.conf"
    conf.parent.mkdir(parents=True)
    conf.write_text("[Desktop]\nDesktopShortcuts=Home, Trash, Computer, Network\n\n[Places]\nPlacesComputer=true\n"
                    "PlacesNetwork=true\n")
    d = home / "Рабочий стол"
    d.mkdir()
    (d / "comp.desktop").write_text("[Desktop Entry]\nType=Link\nName=Computer\nURL=computer:///\n")
    (d / "net.desktop").write_text("[Desktop Entry]\nType=Application\nExec=pcmanfm-qt network:///\n")
    (d / "ok.desktop").write_text("[Desktop Entry]\nType=Link\nURL=/usr/share/applications/aios-chat.desktop\n")
    bm = home / ".config/gtk-3.0/bookmarks"
    bm.parent.mkdir(parents=True)
    bm.write_text("file:///home/u/Документы\nnetwork:/// Сеть\n")
    import os
    fixed = m.fix_unsupported(str(home), "Рабочий стол", os.getuid(), os.getgid())
    assert len(fixed) == 4
    text = conf.read_text()
    assert "PlacesComputer=false" in text and "PlacesNetwork=false" in text and "Computer, Network" not in text
    assert "HiddenPlaces=computer:///, network:///" in text
    for f in d.iterdir():
        assert not any(s in f.read_text() for s in SCHEMES)
    assert "network:" not in bm.read_text() and "Документы" in bm.read_text()
    assert m.fix_unsupported(str(home), "Рабочий стол", os.getuid(), os.getgid()) == []


def test_hidden_places_merge():
    m = _setup()
    fix_unsupported, hidden_places, get_ini_key = m.fix_unsupported, m.hidden_places, m.get_ini_key
    assert hidden_places("@Invalid()") == [] and hidden_places("trash:///, computer:///") == ["trash:///", "computer:///"]
    import tempfile, os
    with tempfile.TemporaryDirectory() as h:
        os.makedirs(f"{h}/.config/pcmanfm-qt/lxqt")
        conf = f"{h}/.config/pcmanfm-qt/lxqt/settings.conf"
        open(conf, "w").write("[Places]\nHiddenPlaces=trash:///\n")
        fix_unsupported(h, "Desktop", os.getuid(), os.getgid())
        t = open(conf).read()
        assert get_ini_key(t, "Places", "HiddenPlaces") == "trash:///, computer:///, network:///"
        assert fix_unsupported(h, "Desktop", os.getuid(), os.getgid()) == []  # второй прогон ничего не меняет

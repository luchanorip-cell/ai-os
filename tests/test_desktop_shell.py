import xml.etree.ElementTree as ET

import pytest

from aios import desktop_shell as sh


def test_constants():
    assert sh.MODIFIER_ORDER == ["W", "A", "C", "S"] and sh.RESERVED_KEYS == ["W-space"]
    assert len(sh.ACTIONS) == 14 and "next-workspace" in sh.ACTIONS


def test_normalize_keys():
    assert sh.normalize_keys("S-W-Return") == "W-S-return"
    assert sh.normalize_keys("A-F4") == "A-f4"
    assert sh.normalize_keys("C-A-S-W-x") == "W-A-C-S-x"
    assert sh.normalize_keys("Print") == "print"
    for bad in ("", "-", "W-", "W-W-a", "X-a", "W--a", "A-C-"):
        with pytest.raises(sh.ShellError):
            sh.normalize_keys(bad)


def test_default_shortcuts():
    d = sh.DEFAULT_SHORTCUTS
    assert {v["action"] for v in d.values()} == set(sh.ACTIONS)
    for v in d.values():
        assert v["action"] in sh.ACTIONS and v["title"].strip()
        sh.normalize_keys(v["keys"])
    assert sh.find_conflicts(d) == []
    by_action = {v["action"]: v["keys"] for v in d.values()}
    assert by_action["terminal"] == "W-Return" and by_action["launcher"] == "W-d" and by_action["chat"] == "W-c"
    assert by_action["files"] == "W-e" and by_action["settings"] == "W-comma" and by_action["lock"] == "W-l"
    assert by_action["close"] == "A-F4" and by_action["next-window"] == "A-Tab" and by_action["screenshot"] == "Print"
    assert all(sh.normalize_keys(v["keys"]) != "W-space" for v in d.values())


def test_conflicts():
    s = {"a": {"keys": "W-S-x", "action": "close", "title": "t"}, "b": {"keys": "S-W-X", "action": "lock", "title": "t"},
         "c": {"keys": "W-y", "action": "chat", "title": "t"}, "d": {"keys": "W-space", "action": "files", "title": "t"},
         "e": {"keys": "A-z", "action": "chat", "title": "t"}}
    r = sh.find_conflicts(s)
    assert r == [{"keys": "W-S-x", "ids": ["a", "b"]}, {"keys": "W-space", "ids": ["d", "<reserved>"]}]
    assert sh.find_conflicts(s, reserved=[]) == [{"keys": "W-S-x", "ids": ["a", "b"]}]
    with pytest.raises(sh.ShellError):
        sh.find_conflicts({"a": {"keys": "bad-", "action": "close", "title": "t"}})


def test_render_rc():
    xml = sh.render_labwc_rc(sh.DEFAULT_SHORTCUTS, theme_name="light", font="A&B <x>", font_size=12)
    root = ET.fromstring(xml)
    assert root.tag == "labwc_config"
    assert root.find("theme/name").text == "aios-light"
    assert root.find("theme/font/name").text == "A&B <x>" and root.find("theme/font/size").text == "12"
    kb = root.findall("keyboard/keybind")
    assert len(kb) == len(sh.DEFAULT_SHORTCUTS)
    assert {k.get("key") for k in kb} == {v["keys"] for v in sh.DEFAULT_SHORTCUTS.values()}
    term = next(k for k in kb if k.get("key") == "W-Return")
    assert term.find("action").get("name") == "Execute" and term.find("action/command").text == "foot"
    left_key = [v["keys"] for v in sh.DEFAULT_SHORTCUTS.values() if v["action"] == "tile-left"][0]
    left = next(k for k in kb if k.get("key") == left_key)
    assert left.find("action").get("name") == "SnapToEdge" and left.find("action").get("direction") == "left"
    ws = next(k for k in kb if k.find("action").get("name") == "GoToDesktop")
    assert ws.find("action").get("to") == "right"
    close = next(k for k in kb if k.get("key") == "A-F4")
    assert close.find("action").get("name") == "Close"
    with pytest.raises(sh.ShellError):
        sh.render_labwc_rc({"a": {"keys": "W-x", "action": "close", "title": "t"}, "b": {"keys": "W-x", "action": "lock", "title": "t"}})
    with pytest.raises(sh.ShellError):
        sh.render_labwc_rc({"a": {"keys": "W-x", "action": "nope", "title": "t"}})


DESKTOP = """# comment
[Desktop Entry]
Type=Application
Name=Text Editor
Name[ru]=Текстовый редактор
Name[ru_RU]=Редактор текста (RU)
Exec=gedit %U
Icon=gedit
Categories=Utility;TextEditor;
Keywords=notepad;write;
Keywords[ru]=блокнот;
Terminal=false

[Desktop Action new]
Name=New
Exec=gedit --new
"""


def test_parse_desktop_entry():
    e = sh.parse_desktop_entry(DESKTOP, "ru")
    assert e == {"name": "Текстовый редактор", "exec": "gedit %U", "icon": "gedit", "categories": ["Utility", "TextEditor"],
                 "keywords": ["notepad", "write", "блокнот"], "terminal": False}
    assert sh.parse_desktop_entry(DESKTOP, "ru_RU")["name"] == "Редактор текста (RU)"
    en = sh.parse_desktop_entry(DESKTOP, "en")
    assert en["name"] == "Text Editor" and en["keywords"] == ["notepad", "write"]
    t = sh.parse_desktop_entry("[Desktop Entry]\nType=Application\nName=T\nExec=htop\nTerminal=true\n")
    assert t["terminal"] is True and t["icon"] == "" and t["categories"] == [] and t["keywords"] == []


@pytest.mark.parametrize("text", [
    "[Desktop Entry]\nType=Link\nName=A\nExec=x\n",
    "[Desktop Entry]\nType=Application\nName=A\nExec=x\nHidden=true\n",
    "[Desktop Entry]\nType=Application\nName=A\nExec=x\nNoDisplay=true\n",
    "[Desktop Entry]\nType=Application\nExec=x\n",
    "[Desktop Entry]\nType=Application\nName=A\n",
    "[Other]\nType=Application\nName=A\nExec=x\n",
    "",
])
def test_desktop_entry_none(text):
    assert sh.parse_desktop_entry(text) is None


def test_clean_exec():
    assert sh.clean_exec("firefox %u") == ["firefox"]
    assert sh.clean_exec('env FOO=1 "my app" %F') == ["env", "FOO=1", "my app"]
    assert sh.clean_exec("app --name=%c") == ["app", "--name="]
    assert sh.clean_exec("app 100%% %i") == ["app", "100%"]
    for bad in ("", "%u", 'app "unclosed'):
        with pytest.raises(sh.ShellError):
            sh.clean_exec(bad)


def test_fuzzy_score():
    f = sh.fuzzy_score
    assert f("", "anything") == 1.0
    assert f("xyz", "firefox") == 0.0 and f("firefoxx", "firefox") == 0.0
    assert f("firefox", "Firefox") == 1.0
    assert f("FIRE", "firefox") == f("fire", "firefox")
    assert 1.0 > f("fire", "firefox") > f("fox", "firefox") > f("ffx", "firefox") > 0.0
    assert f("man", "Text Manager") > f("anag", "Text Manager") > 0
    assert f("tm", "Text Manager") > f("tm", "atomic") > 0
    assert f("fire", "Mozilla Firefox") > f("fox", "Mozilla Firefox")
    for q, t in (("a", "abc"), ("abc", "a b c"), ("z", "z")):
        assert 0.0 <= f(q, t) <= 1.0


def test_swap_layout():
    assert sh.swap_layout("ызщешан") == "spotify"
    assert sh.swap_layout("spotify") == "ызщешан"
    assert sh.swap_layout("Ашкуащч") == "Firefox"
    assert sh.swap_layout("Firefox") == "Ашкуащч"
    assert sh.swap_layout("ЙЦУ") == "QWE" and sh.swap_layout("хъ") == "[]" and sh.swap_layout("жэбю") == ";',."
    assert sh.swap_layout("123 !?") == "123 !?" and sh.swap_layout("") == ""
    s = "terminal"
    assert sh.swap_layout(sh.swap_layout(s)) == s


APPS = [
    {"id": "firefox", "name": "Firefox", "keywords": ["browser", "web"]},
    {"id": "files", "name": "Files", "keywords": ["explorer"]},
    {"id": "foot", "name": "Terminal", "keywords": ["console", "shell"]},
    {"id": "gedit", "name": "Text Editor", "keywords": ["notepad"]},
    {"id": "settings", "name": "Settings", "keywords": []},
]


def ids(r):
    return [a["id"] for a in r]


def test_search_apps():
    assert ids(sh.search_apps(APPS, "fire"))[0] == "firefox"
    assert ids(sh.search_apps(APPS, "xyz")) == []
    assert ids(sh.search_apps(APPS, "notepad")) == ["gedit"]
    assert ids(sh.search_apps(APPS, "browser")) == ["firefox"]
    assert ids(sh.search_apps(APPS, "ашкуащч")) == ["firefox"]
    assert ids(sh.search_apps(APPS, "ктшщ")) == []
    assert ids(sh.search_apps(APPS, "  ")) == ["files", "firefox", "settings", "foot", "gedit"]
    empty = sh.search_apps(APPS, "", usage={"gedit": 5, "foot": 5})
    assert ids(empty) == ["foot", "gedit", "files", "firefox", "settings"]
    assert len(sh.search_apps(APPS, "", limit=2)) == 2
    with pytest.raises(sh.ShellError):
        sh.search_apps(APPS, "a", limit=0)


def test_search_usage_boost_and_order_stability():
    apps = [{"id": "a1", "name": "Alpha", "keywords": []}, {"id": "a2", "name": "Alpine", "keywords": []}]
    base = ids(sh.search_apps(apps, "alp"))
    assert set(base) == {"a1", "a2"}
    boosted = ids(sh.search_apps(apps, "alp", usage={"a2": 10, "a1": 0}))
    assert boosted[0] == "a2"
    same = [{"id": "z", "name": "Same", "keywords": []}, {"id": "y", "name": "Same", "keywords": []}]
    assert ids(sh.search_apps(same, "same")) == ["y", "z"]
    snap = list(apps)
    sh.search_apps(apps, "alp")
    assert apps == snap


def test_notifications_basic_and_expiry():
    n = sh.NotificationCenter()
    a = n.notify("app", "Hi", "b", now=0.0)
    assert a == 1
    assert [x["id"] for x in n.visible(4.9)] == [1]
    assert n.visible(5.0) == []
    v = n.notify("app", "S", "b", urgency="low", now=10.0)
    assert n.visible(12.9)[0]["expires_at"] == 13.0 and n.visible(13.0) == []
    c = n.notify("app", "Zero", now=20.0, timeout_ms=0)
    assert n.visible(10_000)[0]["id"] == c and n.visible(10_000)[0]["expires_at"] is None
    cr = n.notify("app", "Crit", urgency="critical", timeout_ms=1000, now=30.0)
    assert any(x["id"] == cr for x in n.visible(99999))
    with pytest.raises(sh.ShellError):
        n.notify("a", "s", urgency="urgent")


def test_notifications_dedupe_replace_dismiss():
    n = sh.NotificationCenter()
    a = n.notify("mail", "New", "x", now=0.0)
    assert n.notify("mail", "New", "x", now=3.0) == a
    assert n.visible(3.1)[0]["count"] == 2
    assert n.notify("mail", "New", "x", now=7.5) == a
    b = n.notify("mail", "New", "x", now=20.0)
    assert b != a
    assert len(n.history()) == 2 and n.history()[1]["count"] == 3
    r = n.notify("mail", "Changed", "y", now=21.0, replaces_id=b)
    assert r == b and n.visible(21.5)[0]["summary"] == "Changed" and n.visible(21.5)[0]["count"] == 1
    new = n.notify("mail", "Other", now=22.0, replaces_id=999)
    assert new not in (a, b)
    assert n.dismiss(new) is True and n.dismiss(new) is False and n.dismiss(12345) is False
    assert all(x["id"] != new for x in n.visible(22.1))
    assert any(h["id"] == new for h in n.history())


def test_notifications_visible_limit_order_dnd():
    n = sh.NotificationCenter(max_visible=3)
    for i in range(5):
        n.notify("a", f"s{i}", now=float(i))
    v = n.visible(4.5)
    assert [x["summary"] for x in v] == ["s4", "s3", "s2"]
    n.notify("a", "crit", urgency="critical", now=4.2)
    v = n.visible(4.5)
    assert v[0]["urgency"] == "critical" and len(v) == 3
    n.set_dnd(True)
    assert [x["urgency"] for x in n.visible(4.5)] == ["critical"]
    n.set_dnd(False)
    assert len(n.visible(4.5)) == 3


def test_notifications_history_and_unread():
    n = sh.NotificationCenter(history_limit=3)
    assert n.unread() == 0
    for i in range(5):
        n.notify("a", f"s{i}", now=float(i * 10))
    h = n.history()
    assert [x["summary"] for x in h] == ["s4", "s3", "s2"]
    assert n.unread() == 3
    n.mark_all_read()
    assert n.unread() == 0
    n.notify("a", "s4", now=41.0)
    assert n.unread() == 0
    n.notify("a", "fresh", now=100.0)
    assert n.unread() == 1


def test_panel():
    assert sh.DEFAULT_PANEL == {"position": "bottom", "height": 48, "left": ["launcher", "workspaces"], "center": ["chat"],
                                "right": ["layout-indicator", "network", "volume", "battery", "notifications", "clock"]}
    assert sh.validate_panel(sh.DEFAULT_PANEL) == []
    assert "launcher" in sh.KNOWN_WIDGETS and "tray" in sh.KNOWN_WIDGETS and len(sh.KNOWN_WIDGETS) == 11
    import copy
    for mut in (lambda c: c.update(position="left"), lambda c: c.update(height=31), lambda c: c.update(height=73),
                lambda c: c.update(height="48"), lambda c: c["left"].append("bogus"), lambda c: c["left"].append("clock"),
                lambda c: c["center"].clear(), lambda c: c["right"].remove("layout-indicator"), lambda c: c["right"].remove("clock")):
        c = copy.deepcopy(sh.DEFAULT_PANEL)
        mut(c)
        errs = sh.validate_panel(c)
        assert errs and all(isinstance(e, str) and e for e in errs)


def test_chat_geometry():
    assert sh.chat_geometry(1920, 1080) == {"x": 480, "y": 156, "width": 960, "height": 720}
    assert sh.chat_geometry(1920, 1080, panel_position="top")["y"] == 204
    assert sh.chat_geometry(800, 600) == {"x": 40, "y": 24, "width": 720, "height": 504}
    assert sh.chat_geometry(1280, 720) == {"x": 160, "y": 24, "width": 960, "height": 624}
    for args in ((479, 1080), (1920, 100)):
        with pytest.raises(sh.ShellError):
            sh.chat_geometry(*args)
    with pytest.raises(sh.ShellError):
        sh.chat_geometry(1920, 1080, panel_position="left")

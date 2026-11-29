import json

import pytest

from aios import keyboard as kb

RU = {"layouts": ["us", "ru"], "hotkey": "alt_shift"}
EN = {"layouts": ["us"], "hotkey": "super_space"}


def test_constants():
    assert kb.MAX_LAYOUTS == 4 and kb.XKB_MODEL == "pc105"
    assert set(kb.SUPPORTED_LAYOUTS) == {"us", "ru", "ua", "de", "fr", "gb"}
    assert kb.SUPPORTED_LAYOUTS["ru"] == {"name": "Русская", "short": "RU"}
    assert kb.SUPPORTED_LAYOUTS["us"] == {"name": "Английская (US)", "short": "EN"}
    assert kb.HOTKEYS == {
        "alt_shift": {"xkb": "grp:alt_shift_toggle", "combo": "Alt+Shift"},
        "ctrl_shift": {"xkb": "grp:ctrl_shift_toggle", "combo": "Ctrl+Shift"},
        "super_space": {"xkb": "grp:win_space_toggle", "combo": "Super+Space"},
    }
    assert issubclass(kb.KeyboardError, Exception)


def test_validate_ok():
    assert kb.validate_config(RU) == []
    assert kb.validate_config(EN) == []
    assert kb.validate_config({"layouts": ["us", "ru", "ua", "de"], "hotkey": "ctrl_shift"}) == []


@pytest.mark.parametrize("cfg", [
    None, [], "x", {}, {"layouts": ["us"]}, {"layouts": ["us"], "hotkey": "alt_shift", "extra": 1},
    {"layouts": [], "hotkey": "alt_shift"}, {"layouts": "us", "hotkey": "alt_shift"},
    {"layouts": ["us", "ru", "ua", "de", "fr"], "hotkey": "alt_shift"},
    {"layouts": ["us", "xx"], "hotkey": "alt_shift"}, {"layouts": ["us", 5], "hotkey": "alt_shift"},
    {"layouts": ["us", "us"], "hotkey": "alt_shift"}, {"layouts": ["us"], "hotkey": "caps"},
    {"layouts": ["us"], "hotkey": None},
])
def test_validate_errors(cfg):
    errs = kb.validate_config(cfg)
    assert errs and all(isinstance(e, str) and e for e in errs)
    with pytest.raises(kb.KeyboardError):
        kb.xkb_env(cfg)


def test_validate_reports_all_problems_without_repeats():
    errs = kb.validate_config({"layouts": ["us", "us", "us", "xx"], "hotkey": "zzz"})
    assert len(errs) == 3 and len(set(errs)) == 3
    assert len(kb.validate_config({"layouts": ["us", "ru", "ua", "de", "fr"], "hotkey": "alt_shift"})) == 1


def test_xkb_env():
    assert kb.xkb_env(RU) == {"XKB_DEFAULT_MODEL": "pc105", "XKB_DEFAULT_LAYOUT": "us,ru", "XKB_DEFAULT_VARIANT": ",",
                              "XKB_DEFAULT_OPTIONS": "grp:alt_shift_toggle"}
    e = kb.xkb_env({"layouts": ["ru", "us", "ua"], "hotkey": "super_space"})
    assert e["XKB_DEFAULT_LAYOUT"] == "ru,us,ua" and e["XKB_DEFAULT_VARIANT"] == ",," and e["XKB_DEFAULT_OPTIONS"] == "grp:win_space_toggle"
    one = kb.xkb_env(EN)
    assert one["XKB_DEFAULT_LAYOUT"] == "us" and one["XKB_DEFAULT_VARIANT"] == "" and one["XKB_DEFAULT_OPTIONS"] == ""
    assert kb.xkb_env({"layouts": ["us", "ru"], "hotkey": "ctrl_shift"})["XKB_DEFAULT_OPTIONS"] == "grp:ctrl_shift_toggle"


def test_render_labwc_environment():
    assert kb.render_labwc_environment(RU) == (
        "XKB_DEFAULT_MODEL=pc105\nXKB_DEFAULT_LAYOUT=us,ru\nXKB_DEFAULT_VARIANT=,\nXKB_DEFAULT_OPTIONS=grp:alt_shift_toggle\n")
    assert kb.render_labwc_environment(EN).splitlines()[-1] == "XKB_DEFAULT_OPTIONS="


def test_render_default_keyboard():
    assert kb.render_default_keyboard(RU) == (
        'XKBMODEL="pc105"\nXKBLAYOUT="us,ru"\nXKBVARIANT=","\nXKBOPTIONS="grp:alt_shift_toggle"\nBACKSPACE="guess"\n')
    assert 'XKBOPTIONS=""' in kb.render_default_keyboard(EN)


def test_console_config():
    assert kb.console_config(RU) == {"keymap": "us", "layouts": ["us", "ru"], "font": "Cyr_a8x16"}
    assert kb.console_config({"layouts": ["ru", "us"], "hotkey": "alt_shift"})["keymap"] == "ru"
    assert kb.console_config(EN) == {"keymap": "us", "layouts": ["us"], "font": None}
    assert kb.console_config({"layouts": ["de", "ua"], "hotkey": "alt_shift"})["font"] == "Cyr_a8x16"
    assert kb.console_config({"layouts": ["de", "fr"], "hotkey": "alt_shift"})["font"] is None


def test_serialize_parse_roundtrip():
    text = kb.serialize_config(RU)
    assert text == json.dumps(RU, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    assert kb.parse_config(text) == RU
    with pytest.raises(kb.KeyboardError):
        kb.parse_config("{not json")
    with pytest.raises(kb.KeyboardError):
        kb.parse_config('{"layouts": ["xx"], "hotkey": "alt_shift"}')
    with pytest.raises(kb.KeyboardError):
        kb.parse_config("[]")
    with pytest.raises(kb.KeyboardError):
        kb.serialize_config({"layouts": [], "hotkey": "alt_shift"})


def test_render_target_files():
    f = kb.render_target_files(RU)
    assert set(f) == {"/etc/default/keyboard", "/etc/aios/labwc/environment", "/etc/aios/keyboard.json"}
    assert f["/etc/default/keyboard"] == kb.render_default_keyboard(RU)
    assert f["/etc/aios/labwc/environment"] == kb.render_labwc_environment(RU)
    assert kb.parse_config(f["/etc/aios/keyboard.json"]) == RU
    with pytest.raises(kb.KeyboardError):
        kb.render_target_files({})


def test_default_config_for_language():
    assert kb.default_config_for_language("ru") == {"layouts": ["us", "ru"], "hotkey": "alt_shift"}
    assert kb.default_config_for_language("en") == {"layouts": ["us"], "hotkey": "alt_shift"}
    for lang in ("de", "", "RU"):
        with pytest.raises(kb.KeyboardError):
            kb.default_config_for_language(lang)
    for lang in ("ru", "en"):
        assert kb.validate_config(kb.default_config_for_language(lang)) == []


def test_state_and_cycle():
    s = kb.initial_state(RU)
    assert s == {"layouts": ["us", "ru"], "index": 0} and kb.current(s) == "us"
    s2 = kb.cycle(s)
    assert s2["index"] == 1 and kb.current(s2) == "ru" and s["index"] == 0
    assert kb.cycle(s2)["index"] == 0
    three = kb.initial_state({"layouts": ["us", "ru", "ua"], "hotkey": "alt_shift"})
    assert kb.cycle(three, -1)["index"] == 2 and kb.cycle(three, 5)["index"] == 2 and kb.cycle(three, 0) == three
    with pytest.raises(kb.KeyboardError):
        kb.initial_state({"layouts": [], "hotkey": "alt_shift"})


def test_cycle_does_not_alias_layouts():
    s = kb.initial_state(RU)
    c = kb.cycle(s)
    c["layouts"].append("zz")
    assert s["layouts"] == ["us", "ru"]


def test_set_layout():
    s = kb.initial_state(RU)
    assert kb.set_layout(s, "ru")["index"] == 1 and kb.set_layout(kb.set_layout(s, "ru"), "us")["index"] == 0
    with pytest.raises(kb.KeyboardError):
        kb.set_layout(s, "de")


def test_state_from_group():
    assert kb.state_from_group(RU, 1) == {"layouts": ["us", "ru"], "index": 1}
    for bad in (-1, 2, True, 1.0, "1", None):
        with pytest.raises(kb.KeyboardError):
            kb.state_from_group(RU, bad)


def test_indicator():
    s = kb.state_from_group(RU, 1)
    assert kb.indicator(s) == {"code": "ru", "label": "RU", "name": "Русская", "position": "2/2"}
    assert kb.indicator(kb.initial_state(RU)) == {"code": "us", "label": "EN", "name": "Английская (US)", "position": "1/2"}
    assert kb.indicator(kb.initial_state(EN))["position"] == "1/1"


def test_edit_layouts_add_remove():
    cfg = {"layouts": ["us", "ru"], "hotkey": "alt_shift"}
    snap = json.dumps(cfg)
    assert kb.edit_layouts(cfg, "add", "ua") == {"layouts": ["us", "ru", "ua"], "hotkey": "alt_shift"}
    assert json.dumps(cfg) == snap
    assert kb.edit_layouts(cfg, "remove", "us") == {"layouts": ["ru"], "hotkey": "alt_shift"}
    for op, arg in (("add", "ru"), ("add", "xx"), ("add", None), ("remove", "de"), ("remove", None)):
        with pytest.raises(kb.KeyboardError):
            kb.edit_layouts(cfg, op, arg)
    with pytest.raises(kb.KeyboardError):
        kb.edit_layouts({"layouts": ["us"], "hotkey": "alt_shift"}, "remove", "us")
    full = {"layouts": ["us", "ru", "ua", "de"], "hotkey": "alt_shift"}
    with pytest.raises(kb.KeyboardError):
        kb.edit_layouts(full, "add", "fr")


def test_edit_layouts_move_and_hotkey():
    cfg = {"layouts": ["us", "ru", "ua"], "hotkey": "alt_shift"}
    assert kb.edit_layouts(cfg, "up", "ru")["layouts"] == ["ru", "us", "ua"]
    assert kb.edit_layouts(cfg, "down", "ru")["layouts"] == ["us", "ua", "ru"]
    assert kb.edit_layouts(cfg, "up", "us") == cfg and kb.edit_layouts(cfg, "down", "ua") == cfg
    assert kb.edit_layouts(cfg, "hotkey", "super_space") == {"layouts": ["us", "ru", "ua"], "hotkey": "super_space"}
    for op, arg in (("up", "de"), ("down", None), ("hotkey", "caps"), ("hotkey", None), ("rename", "x")):
        with pytest.raises(kb.KeyboardError):
            kb.edit_layouts(cfg, op, arg)
    with pytest.raises(kb.KeyboardError):
        kb.edit_layouts({"layouts": [], "hotkey": "alt_shift"}, "add", "us")


def test_diff_config():
    a = RU
    same = kb.diff_config(a, dict(a))
    assert same == {"layouts_changed": False, "hotkey_changed": False, "compositor_reload": False, "console_reload": False}
    b = kb.edit_layouts(a, "hotkey", "ctrl_shift")
    assert kb.diff_config(a, b) == {"layouts_changed": False, "hotkey_changed": True, "compositor_reload": True, "console_reload": False}
    c = kb.edit_layouts(a, "up", "ru")
    assert kb.diff_config(a, c) == {"layouts_changed": True, "hotkey_changed": False, "compositor_reload": True, "console_reload": True}
    d = kb.edit_layouts(a, "add", "de")
    r = kb.diff_config(a, d)
    assert r["layouts_changed"] and r["compositor_reload"] and r["console_reload"] is True
    # смена сочетания при одной раскладке ничего не перезагружает
    e = kb.diff_config(EN, kb.edit_layouts(EN, "hotkey", "alt_shift"))
    assert e == {"layouts_changed": False, "hotkey_changed": True, "compositor_reload": False, "console_reload": False}


@pytest.mark.parametrize("src,expected", [
    ("Shift+Alt", "alt+shift"), ("Win+SPACE", "super+space"), ("Ctrl+Shift+C", "ctrl+shift+c"),
    ("  control + SHIFT ", "ctrl+shift"), ("Super+Space", "super+space"), ("Mod4+Return", "super+return"),
    ("Alt+Alt+Tab", "alt+tab"), ("Logo+Meta+x", "super+x"), ("Mod1+F4", "alt+f4"), ("Super+Shift+Ctrl+Alt+q", "ctrl+alt+shift+super+q"),
])
def test_normalize_combo(src, expected):
    assert kb.normalize_combo(src) == expected


@pytest.mark.parametrize("bad", ["", "Alt++", "+Shift", "  "])
def test_normalize_combo_errors(bad):
    with pytest.raises(kb.KeyboardError):
        kb.normalize_combo(bad)


def test_hotkey_conflicts():
    sc = ["Super+Space", "Alt+Shift+Tab", "win+space", "Ctrl+Shift", "Alt++", "Shift+ALT", "Super+Return"]
    assert kb.hotkey_conflicts("super_space", sc) == ["Super+Space", "win+space"]
    assert kb.hotkey_conflicts("alt_shift", sc) == ["Shift+ALT"]
    assert kb.hotkey_conflicts("ctrl_shift", sc) == ["Ctrl+Shift"]
    assert kb.hotkey_conflicts("alt_shift", []) == []
    with pytest.raises(kb.KeyboardError):
        kb.hotkey_conflicts("caps", sc)


def test_summary_ru():
    assert kb.summary_ru(RU) == "Раскладки: Английская (US), Русская; переключение: Alt+Shift"
    assert kb.summary_ru(EN) == "Раскладки: Английская (US)"
    assert kb.summary_ru({"layouts": ["ru", "gb"], "hotkey": "super_space"}) == "Раскладки: Русская, Английская (UK); переключение: Super+Space"
    with pytest.raises(kb.KeyboardError):
        kb.summary_ru({})


def test_convert_layout_text_words():
    assert kb.convert_layout_text("ghbdtn", "us", "ru") == "привет"
    assert kb.convert_layout_text("Ghbdtn,", "us", "ru") == "Приветб"
    assert kb.convert_layout_text("руддщ", "ru", "us") == "hello"
    assert kb.convert_layout_text("Руддщ Цщкдв!", "ru", "us") == "Hello World!"
    assert kb.convert_layout_text("ls -la", "us", "ru") == "ды -дф"
    assert kb.convert_layout_text("12 34", "us", "ru") == "12 34"


def test_convert_layout_text_punctuation():
    assert kb.convert_layout_text("[];',./`", "us", "ru") == "хъжэбю.ё"
    assert kb.convert_layout_text('{}:"<>?~', "us", "ru") == "ХЪЖЭБЮ,Ё"
    assert kb.convert_layout_text("хъжэбю.ё", "ru", "us") == "[];',./`"
    assert kb.convert_layout_text("ХЪЖЭБЮ,Ё", "ru", "us") == '{}:"<>?~'


def test_convert_layout_text_roundtrip_and_identity():
    letters = "qwertyuiop[]asdfghjkl;'zxcvbnm,./`QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?~"
    ru = kb.convert_layout_text(letters, "us", "ru")
    assert len(ru) == len(letters) and len(set(ru)) == len(ru)
    assert kb.convert_layout_text(ru, "ru", "us") == letters
    assert kb.convert_layout_text("abc", "us", "us") == "abc" and kb.convert_layout_text("абв", "ru", "ru") == "абв"
    assert kb.convert_layout_text("", "us", "ru") == ""


def test_convert_layout_text_unsupported():
    for pair in (("us", "de"), ("de", "ru"), ("xx", "yy")):
        with pytest.raises(kb.KeyboardError):
            kb.convert_layout_text("a", *pair)

import copy
import re
import string

import pytest

from aios import installer_flow as f

CYR = re.compile("[А-Яа-яЁё]")


def full_answers():
    return {"language": "ru_RU.UTF-8", "keyboard": {"layouts": ["us", "ru"], "switch": "alt_shift"}, "timezone": "Europe/Moscow",
            "network": {"mode": "dhcp"}, "disk": {"device": "/dev/sda"}, "model": "auto",
            "user": {"username": "anton", "hostname": "aios-pc", "password": "S3cret-pw!", "password_hash": "$6$abc$HASHVALUE"}}


def filled(state=None):
    s = state or f.initial_state()
    for k, v in full_answers().items():
        s = f.reduce(s, {"type": "set", "step": k, "value": v})
    return s


def test_constants():
    assert f.STEPS == ["welcome", "language", "keyboard", "timezone", "network", "disk", "model", "user", "summary", "install", "done"]
    assert f.INSTALL_PHASES == ["partition", "format", "system", "models", "bootloader", "configure", "finalize"]
    assert f.DATA_STEPS == f.STEPS[1:8]


def test_initial_state():
    s = f.initial_state()
    assert s == {"step": "welcome", "lang": "ru", "frontend": "gui", "answers": {}, "errors": {}, "history": []}
    assert f.initial_state(frontend="text", lang="en")["frontend"] == "text"
    for kw in (dict(frontend="x"), dict(lang="de")):
        with pytest.raises(f.FlowError):
            f.initial_state(**kw)


def test_reduce_is_pure():
    s = f.initial_state()
    snap = copy.deepcopy(s)
    f.reduce(s, {"type": "next"})
    f.reduce(s, {"type": "set", "step": "language", "value": "ru_RU.UTF-8"})
    assert s == snap


def test_walk_forward_and_back():
    s = f.initial_state()
    s = f.reduce(s, {"type": "next"})
    assert s["step"] == "language" and s["history"] == ["welcome"]
    blocked = f.reduce(s, {"type": "next"})
    assert blocked["step"] == "language" and "language" in blocked["errors"] and CYR.search(blocked["errors"]["language"])
    s = f.reduce(s, {"type": "set", "step": "language", "value": "ru_RU.UTF-8"})
    assert s["step"] == "language" and s["answers"]["language"] == "ru_RU.UTF-8"
    s = f.reduce(s, {"type": "next"})
    assert s["step"] == "keyboard"
    s = f.reduce(s, {"type": "back"})
    assert s["step"] == "language" and s["history"] == ["welcome"]
    assert f.reduce(s, {"type": "back"})["step"] == "welcome"
    with pytest.raises(f.FlowError):
        f.reduce(f.initial_state(), {"type": "back"})


def test_validators():
    def v_lang(value):
        if value != "ru_RU.UTF-8":
            raise ValueError("Плохая локаль")
        return value.upper()
    val = {"language": v_lang}
    s = f.reduce(f.initial_state(), {"type": "set", "step": "language", "value": "xx"}, validators=val)
    assert s["errors"]["language"] == "Плохая локаль" and "language" not in s["answers"]
    s = f.reduce(s, {"type": "next"}, validators=val)
    assert s["step"] == "welcome" or s["errors"]
    s = f.reduce(s, {"type": "set", "step": "language", "value": "ru_RU.UTF-8"}, validators=val)
    assert s["answers"]["language"] == "RU_RU.UTF-8" and "language" not in s["errors"]
    with pytest.raises(f.FlowError):
        f.reduce(s, {"type": "set", "step": "bogus", "value": 1})
    with pytest.raises(f.FlowError):
        f.reduce(s, {"type": "zzz"})


def test_error_blocks_next_even_if_answer_exists():
    s = f.reduce(f.initial_state(), {"type": "next"})
    s = f.reduce(s, {"type": "set", "step": "language", "value": "ru_RU.UTF-8"})
    s["errors"]["language"] = "ошибка"
    assert f.can_go_next(s) is False


def go_to_summary():
    s = filled()
    s["step"] = "summary"
    s["history"] = list(f.STEPS[:8])
    return s


def test_summary_requires_all_and_confirm():
    s = go_to_summary()
    assert f.can_go_next(s) is False
    s2 = f.reduce(s, {"type": "next"})
    assert s2["step"] == "summary" and s2["errors"]
    s = f.reduce(s, {"type": "set", "step": "confirm_erase", "value": True})
    assert f.can_go_next(s) is True
    s = f.reduce(s, {"type": "next"})
    assert s["step"] == "install"
    missing = go_to_summary()
    del missing["answers"]["model"]
    missing = f.reduce(missing, {"type": "set", "step": "confirm_erase", "value": True})
    assert f.can_go_next(missing) is False


def test_install_and_done_rules():
    s = go_to_summary()
    s = f.reduce(s, {"type": "set", "step": "confirm_erase", "value": True})
    s = f.reduce(s, {"type": "next"})
    for act in ({"type": "next"}, {"type": "back"}, {"type": "jump", "step": "language"}):
        with pytest.raises(f.FlowError):
            f.reduce(s, act)
    d = f.reduce(s, {"type": "finish"})
    assert d["step"] == "done"
    for act in ({"type": "next"}, {"type": "back"}, {"type": "finish"}):
        with pytest.raises(f.FlowError):
            f.reduce(d, act)
    with pytest.raises(f.FlowError):
        f.reduce(f.initial_state(), {"type": "finish"})


def test_jump():
    s = filled()
    s = f.reduce(s, {"type": "next"})
    s = f.reduce(s, {"type": "next"})
    s = f.reduce(s, {"type": "next"})
    assert s["step"] == "timezone"
    j = f.reduce(s, {"type": "jump", "step": "language"})
    assert j["step"] == "language"
    with pytest.raises(f.FlowError):
        f.reduce(s, {"type": "jump", "step": "user"})
    with pytest.raises(f.FlowError):
        f.reduce(s, {"type": "jump", "step": "install"})


def test_phase_weights():
    for a in ("copy", "download", "none"):
        w = f.phase_weights(a)
        assert list(w) == f.INSTALL_PHASES and sum(w.values()) == 100
    assert f.phase_weights("copy") == f.phase_weights("download") == dict(partition=3, format=2, system=15, models=65, bootloader=5, configure=7, finalize=3)
    assert f.phase_weights("none") == dict(partition=5, format=5, system=60, models=0, bootloader=10, configure=15, finalize=5)
    with pytest.raises(f.FlowError):
        f.phase_weights("x")


def test_install_progress():
    w = f.phase_weights("copy")
    assert f.install_progress(w, "partition", 0) == 0
    assert f.install_progress(w, "system", 0) == 5
    assert f.install_progress(w, "system", 0.5) == 12.5
    assert f.install_progress(w, "models", 1) == 85
    assert f.install_progress(w, "finalize", 1) == 100
    assert f.install_progress(w, "models", 2) == 85 and f.install_progress(w, "models", -1) == 20
    prev = -1
    for p in f.INSTALL_PHASES:
        for fr in (0, 0.3, 1):
            cur = f.install_progress(w, p, fr)
            assert cur >= prev
            prev = cur
    with pytest.raises(f.FlowError):
        f.install_progress(w, "nope", 0)


def test_eta():
    assert f.eta_seconds(60, 50) == 60
    assert f.eta_seconds(30, 25) == 90
    assert f.eta_seconds(10, 0) is None and f.eta_seconds(10, 101) is None
    assert f.eta_seconds(77, 100) == 0
    with pytest.raises(f.FlowError):
        f.eta_seconds(-1, 10)


def test_catalog_complete():
    assert f.missing_keys() == {"ru": [], "en": []}
    req = f.REQUIRED_KEYS
    assert req[:11] == [f"step.{s}" for s in f.STEPS]
    assert "phase.partition" in req and "msg.erase_warning" in req and "err.password_mismatch" in req
    ph = lambda s: set(string.Formatter().parse(s))
    for k in req:
        ru, en = f.CATALOG["ru"][k], f.CATALOG["en"][k]
        assert ru.strip() and en.strip()
        assert CYR.search(ru), k
        assert not CYR.search(en), k
        names = lambda s: {x[1] for x in string.Formatter().parse(s) if x[1]}
        assert names(ru) == names(en), k
    assert {x[1] for x in string.Formatter().parse(f.CATALOG["ru"]["msg.erase_warning"]) if x[1]} == {"device"}
    assert {x[1] for x in string.Formatter().parse(f.CATALOG["en"]["msg.progress"]) if x[1]} == {"percent"}


def test_missing_keys_detects():
    cat = {"ru": dict(f.CATALOG["ru"]), "en": dict(f.CATALOG["en"])}
    del cat["en"]["btn.next"]
    del cat["ru"]["step.disk"]
    r = f.missing_keys(cat)
    assert r["en"] == ["btn.next"] and r["ru"] == ["step.disk"]


def test_t():
    assert "/dev/sda" in f.t("ru", "msg.erase_warning", device="/dev/sda")
    assert "42" in f.t("en", "msg.progress", percent=42)
    for args in (("de", "btn.next"), ("ru", "no.such")):
        with pytest.raises(f.FlowError):
            f.t(*args)
    with pytest.raises(f.FlowError):
        f.t("ru", "msg.erase_warning")


def test_choose_frontend():
    assert f.choose_frontend("quiet aios.mode=install", drm_available=True) == "gui"
    assert f.choose_frontend("quiet aios.mode=install", drm_available=False) == "text"
    assert f.choose_frontend("aios.mode=install-text", drm_available=True) == "text"
    assert f.choose_frontend("aios.ui=text aios.mode=install", drm_available=True) == "text"
    assert f.choose_frontend("aios.mode=live", drm_available=True) == "gui"
    assert f.choose_frontend("", drm_available=True) == "gui"


OPTS = [{"id": "ru", "label": "Русский"}, {"id": "en", "label": "English"}]


def test_menu_render():
    assert f.render_text_menu("Язык", OPTS) == "Язык\n\n  1) Русский\n  2) English\n\n> "
    assert f.render_text_menu("Язык", OPTS, default="en") == "Язык\n\n  1) Русский\n  2) English *\n\n[2]> "
    for kw in (dict(options=[]), dict(options=[OPTS[0], OPTS[0]]), dict(options=OPTS, default="zz")):
        args = dict(title="t", options=OPTS)
        args.update(kw)
        with pytest.raises(f.FlowError):
            f.render_text_menu(**args)


def test_menu_parse():
    assert f.parse_menu_choice("2", OPTS) == "en"
    assert f.parse_menu_choice(" 1 \n", OPTS) == "ru"
    assert f.parse_menu_choice("EN", OPTS) == "en"
    assert f.parse_menu_choice("русский", OPTS) == "ru"
    assert f.parse_menu_choice("", OPTS, default="ru") == "ru"
    for raw in ("", "0", "3", "xx", "-1"):
        with pytest.raises(f.FlowError):
            f.parse_menu_choice(raw, OPTS)
    with pytest.raises(f.FlowError) as e:
        f.parse_menu_choice("zz", OPTS)
    assert CYR.search(str(e.value))


def test_summary_hides_secrets():
    a = full_answers()
    text = f.render_summary(a, "ru")
    assert "anton @ aios-pc" in text and "/dev/sda" in text and "Europe/Moscow" in text and "us, ru" in text
    for secret in ("S3cret-pw!", "$6$abc$HASHVALUE"):
        assert secret not in text
    assert text.splitlines()[-1] == f.t("ru", "msg.erase_warning", device="/dev/sda")
    assert text.splitlines()[-2] == ""
    assert f.t("ru", "step.disk") + ": /dev/sda" in text
    en = f.render_summary(a, "en")
    assert f.t("en", "step.timezone") + ": Europe/Moscow" in en
    bad = full_answers()
    del bad["disk"]
    with pytest.raises(f.FlowError):
        f.render_summary(bad, "ru")

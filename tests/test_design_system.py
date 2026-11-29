import json
import re
from pathlib import Path

import pytest

from aios import design_system as ds

CYR = re.compile("[А-Яа-яЁё]")


def test_luminance_and_contrast():
    assert ds.relative_luminance("#ffffff") == 1.0
    assert ds.relative_luminance("#000000") == 0.0
    assert abs(ds.relative_luminance("#808080") - 0.2159) < 0.001
    assert ds.relative_luminance("#FFFFFF") == 1.0
    assert ds.contrast_ratio("#000000", "#ffffff") == 21.0
    assert ds.contrast_ratio("#ffffff", "#000000") == 21.0
    assert ds.contrast_ratio("#ffffff", "#ffffff") == 1.0
    assert ds.contrast_ratio("#777777", "#ffffff") == 4.48
    assert ds.contrast_ratio("#767676", "#ffffff") == 4.54


@pytest.mark.parametrize("bad", ["fff", "#fff", "#gggggg", "ffffff", "", "#1234567", None, 5])
def test_bad_colors(bad):
    with pytest.raises(ds.DesignError):
        ds.relative_luminance(bad)


def test_themes_shape_and_accessibility():
    assert set(ds.THEMES) == {"dark", "light"}
    for name, t in ds.THEMES.items():
        assert set(t) == set(ds.REQUIRED_COLORS), name
        for v in t.values():
            assert re.fullmatch("#[0-9a-f]{6}", v)
        assert ds.check_accessibility(t) == [], (name, ds.check_accessibility(t))
    assert ds.relative_luminance(ds.THEMES["dark"]["bg"]) < ds.relative_luminance(ds.THEMES["light"]["bg"])


def test_accessibility_detects_problems():
    bad = dict(ds.THEMES["dark"])
    bad["text"] = bad["bg"]
    r = ds.check_accessibility(bad)
    assert len(r) >= 3 and all(CYR.search(x) for x in r)
    bad2 = dict(ds.THEMES["light"])
    bad2["accent_text"] = bad2["accent"]
    r2 = ds.check_accessibility(bad2)
    assert len(r2) == 1
    bad3 = dict(ds.THEMES["light"])
    bad3["focus"] = bad3["bg"]
    assert len(ds.check_accessibility(bad3)) == 1
    missing = dict(ds.THEMES["dark"])
    del missing["focus"]
    with pytest.raises(ds.DesignError):
        ds.check_accessibility(missing)
    broken = dict(ds.THEMES["dark"], text="red")
    with pytest.raises(ds.DesignError):
        ds.check_accessibility(broken)


def test_type_scale():
    assert ds.type_scale() == {"xs": 10.24, "sm": 12.8, "base": 16.0, "lg": 20.0, "xl": 25.0, "2xl": 31.25, "3xl": 39.06, "4xl": 48.83}
    assert list(ds.type_scale()) == ["xs", "sm", "base", "lg", "xl", "2xl", "3xl", "4xl"]
    assert ds.type_scale(base_px=10, ratio=1.5)["lg"] == 15.0
    for kw in (dict(base_px=0), dict(base_px=-1), dict(ratio=1.05), dict(ratio=1.7)):
        with pytest.raises(ds.DesignError):
            ds.type_scale(**kw)


def test_scales():
    assert ds.FONTS == {"sans": ["Inter", "Cantarell", "DejaVu Sans", "sans-serif"], "mono": ["JetBrains Mono", "DejaVu Sans Mono", "monospace"]}
    assert list(ds.SPACING) == ["0", "1", "2", "3", "4", "6", "8", "12", "16"]
    assert all(v == 4 * int(k) for k, v in ds.SPACING.items())
    assert ds.RADII == {"sm": 6, "md": 10, "lg": 16, "full": 9999}


def test_motion():
    assert ds.MOTION["duration_ms"] == {"fast": 120, "normal": 200, "slow": 320}
    assert ds.MOTION["easing"] == {"standard": "cubic-bezier(0.2, 0, 0, 1)", "emphasized": "cubic-bezier(0.3, 0, 0, 1)"}
    assert ds.motion_for(False) == ds.MOTION
    r = ds.motion_for(True)
    assert r["duration_ms"] == {"fast": 0, "normal": 0, "slow": 0} and r["easing"] == ds.MOTION["easing"]
    r["duration_ms"]["fast"] = 999
    assert ds.MOTION["duration_ms"]["fast"] == 120
    c = ds.motion_for(False)
    c["duration_ms"]["fast"] = 1
    assert ds.MOTION["duration_ms"]["fast"] == 120


def test_pick_theme():
    assert ds.pick_theme("dark", system_prefers_dark=False) == "dark"
    assert ds.pick_theme("light", system_prefers_dark=True) == "light"
    assert ds.pick_theme("auto", system_prefers_dark=True) == "dark"
    assert ds.pick_theme("auto", system_prefers_dark=False) == "light"
    assert ds.pick_theme("schedule", system_prefers_dark=True, hour=7) == "light"
    assert ds.pick_theme("schedule", system_prefers_dark=True, hour=18) == "light"
    assert ds.pick_theme("schedule", system_prefers_dark=False, hour=19) == "dark"
    assert ds.pick_theme("schedule", system_prefers_dark=False, hour=0) == "dark"
    assert ds.pick_theme("schedule", system_prefers_dark=False, hour=6) == "dark"
    for kw in (dict(setting="schedule"), dict(setting="schedule", hour=24), dict(setting="schedule", hour=-1), dict(setting="blue")):
        with pytest.raises(ds.DesignError):
            ds.pick_theme(system_prefers_dark=True, **kw)


def test_render_css():
    css = ds.render_css()
    assert css == ds.render_css()
    for frag in ('--font-sans: "Inter", "Cantarell", "DejaVu Sans", sans-serif;', '--font-mono: "JetBrains Mono", "DejaVu Sans Mono", monospace;',
                 "--space-4: 16px;", "--space-16: 64px;", "--radius-md: 10px;", "--text-lg: 20px;", "--text-xs: 10.24px;",
                 "--motion-fast: 120ms;", "--motion-slow: 320ms;", "--ease-standard: cubic-bezier(0.2, 0, 0, 1);",
                 ':root[data-theme="dark"]', ':root[data-theme="light"]', ":root:not([data-theme])",
                 "@media (prefers-color-scheme: light)", "@media (prefers-reduced-motion: reduce)",
                 "--motion-normal: 0ms;"):
        assert frag in css, frag
    dark = ds.THEMES["dark"]
    assert f"--color-surface-alt: {dark['surface_alt']};" in css and f"--color-accent-text: {ds.THEMES['light']['accent_text']};" in css
    assert css.count("{") == css.count("}")


def test_render_qml():
    q = ds.render_qml("dark")
    lines = q.splitlines()
    assert lines[0] == "pragma Singleton" and lines[1] == "import QtQuick"
    assert "QtObject {" in q and q.rstrip().endswith("}")
    t = ds.THEMES["dark"]
    assert f'readonly property color surfaceAlt: "{t["surface_alt"]}"' in q
    assert f'readonly property color textMuted: "{t["text_muted"]}"' in q
    assert f'readonly property color accentText: "{t["accent_text"]}"' in q
    for frag in ("readonly property int durationFast: 120", "readonly property int durationSlow: 320", "readonly property int radiusMd: 10",
                 'readonly property string fontSans: "Inter"', 'readonly property string fontMono: "JetBrains Mono"'):
        assert frag in q
    assert "radiusFull" not in q
    assert ds.render_qml("light") != q
    with pytest.raises(ds.DesignError):
        ds.render_qml("blue")


def test_theme_json():
    d = json.loads(ds.render_theme_json())
    assert set(d) == {"themes", "fonts", "spacing", "radii", "text_scale", "motion"}
    assert d["text_scale"] == ds.type_scale() and d["themes"]["dark"] == ds.THEMES["dark"]


def test_write_all(tmp_path):
    out = tmp_path / "gen" / "tokens"
    names = ds.write_all(str(out))
    assert names == ["theme-dark.qml", "theme-light.qml", "theme.json", "tokens.css"]
    for n in names:
        assert (out / n).is_file()
    assert (out / "tokens.css").read_text(encoding="utf-8") == ds.render_css()
    assert (out / "theme-light.qml").read_text(encoding="utf-8") == ds.render_qml("light")
    with pytest.raises(ds.DesignError):
        ds.write_all("")

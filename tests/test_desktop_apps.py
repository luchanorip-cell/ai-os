import re

import pytest

from aios import desktop_apps as da

CYR = re.compile("[А-Яа-яЁё]")


def E(name, is_dir=False, size=0, mtime=0):
    return {"name": name, "is_dir": is_dir, "size": size, "mtime": mtime}


def names(r):
    return [e["name"] for e in r]


def test_sort_natural_and_hidden():
    es = [E("file10.txt"), E("File2.txt"), E(".hidden"), E("docs", True), E("Zdir", True), E("file1.txt"), E("apps", True)]
    assert names(da.sort_entries(es)) == ["apps", "docs", "Zdir", "file1.txt", "File2.txt", "file10.txt"]
    assert names(da.sort_entries(es, show_hidden=True)) == ["apps", "docs", "Zdir", ".hidden", "file1.txt", "File2.txt", "file10.txt"]
    r = da.sort_entries(es, reverse=True)
    assert names(r) == ["Zdir", "docs", "apps", "file10.txt", "File2.txt", "file1.txt"]
    r = da.sort_entries(es, dirs_first=False)
    assert names(r) == ["apps", "docs", "file1.txt", "File2.txt", "file10.txt", "Zdir"]
    snap = list(es)
    da.sort_entries(es)
    assert es == snap


def test_sort_keys():
    es = [E("b", size=5, mtime=3), E("a", size=9, mtime=1), E("c", size=1, mtime=2), E("d", True, size=99999, mtime=7), E("e", True, size=1, mtime=0)]
    assert names(da.sort_entries(es, key="size")) == ["d", "e", "c", "b", "a"]
    assert names(da.sort_entries(es, key="size", reverse=True)) == ["e", "d", "a", "b", "c"]
    assert names(da.sort_entries(es, key="mtime", dirs_first=False)) == ["e", "a", "c", "b", "d"]
    ex = [E("x.txt"), E("y"), E("a.PNG"), E("b.png"), E("c.md")]
    assert names(da.sort_entries(ex, key="type")) == ["y", "c.md", "a.PNG", "b.png", "x.txt"]
    with pytest.raises(da.DesktopError):
        da.sort_entries(es, key="color")


def test_human_size():
    assert da.human_size(0) == "0 Б" and da.human_size(1023) == "1023 Б"
    assert da.human_size(1024) == "1.0 КиБ" and da.human_size(1536) == "1.5 КиБ"
    assert da.human_size(1024 ** 2) == "1.0 МиБ" and da.human_size(48410988384) == "45.1 ГиБ"
    assert da.human_size(1024 ** 4) == "1.0 ТиБ" and da.human_size(5 * 1024 ** 5) == "5120.0 ТиБ"
    with pytest.raises(da.DesktopError):
        da.human_size(-1)


@pytest.mark.parametrize("src,exp", [
    ("/", "/"), ("//a//b/", "/a/b"), ("/a/./b", "/a/b"), ("/a/b/../c", "/a/c"), ("/..", "/"), ("/a/../../b", "/b"), ("/home/x/", "/home/x"),
])
def test_normalize(src, exp):
    assert da.normalize_path(src) == exp


@pytest.mark.parametrize("bad", ["", "a/b", "~", "../x", "/a\x00b"])
def test_normalize_bad(bad):
    with pytest.raises(da.DesktopError):
        da.normalize_path(bad)


def test_breadcrumbs():
    assert da.breadcrumbs("/home/anton/docs") == [{"name": "/", "path": "/"}, {"name": "home", "path": "/home"},
                                                  {"name": "anton", "path": "/home/anton"}, {"name": "docs", "path": "/home/anton/docs"}]
    assert da.breadcrumbs("/") == [{"name": "/", "path": "/"}]
    assert da.breadcrumbs("/a/b/../c/") == [{"name": "/", "path": "/"}, {"name": "a", "path": "/a"}, {"name": "c", "path": "/a/c"}]


@pytest.mark.parametrize("path,cls", [
    ("/", "protected"), ("/home", "protected"), ("/tmp", "protected"), ("/etc", "protected"), ("/models", "protected"),
    ("/usr", "protected"), ("/usr/bin/ls", "protected"), ("/boot/efi/EFI/BOOT/BOOTX64.EFI", "protected"), ("/proc/1", "protected"),
    ("/dev/null", "protected"), ("/run/x", "protected"), ("/lib64/ld.so", "protected"),
    ("/home/anton", "protected"), ("/home/other", "protected"), ("/home/anton/../anton", "protected"),
    ("/etc/ssh/sshd_config", "system"), ("/var/log/x", "system"), ("/models/Qwen3-8B-Q4_K_M.gguf", "system"), ("/aios/x", "system"),
    ("/.snapshots/1", "system"), ("/root/.bashrc", "system"), ("/weird/top", "system"),
    ("/home/anton/docs/a.txt", "user"), ("/tmp/x", "user"), ("/media/usb/a", "user"), ("/mnt/share/a", "user"),
    ("/home/anton/../../etc/passwd", "system"),
])
def test_classify(path, cls):
    assert da.classify_path(path, home="/home/anton") == cls


def test_classify_home_optional():
    assert da.classify_path("/home/anton/a") == "user"
    assert da.classify_path("/home/anton") == "protected"


def test_trash_name_and_info():
    assert da.trash_name("a.txt", set()) == "a.txt"
    assert da.trash_name("a.txt", {"a.txt"}) == "a.txt.2"
    assert da.trash_name("a.txt", ["a.txt", "a.txt.2", "a.txt.3"]) == "a.txt.4"
    assert da.trash_name("a.txt", {"a.txt", "a.txt.3"}) == "a.txt.2"
    for bad in ("", "a/b"):
        with pytest.raises(da.DesktopError):
            da.trash_name(bad, set())
    assert da.trash_info("/home/anton/My Docs/a б.txt", "2026-11-28T21:30:05") == (
        "[Trash Info]\nPath=/home/anton/My%20Docs/a%20%D0%B1.txt\nDeletionDate=2026-11-28T21:30:05\n")
    for d in ("2026-11-28", "2026-11-28 21:30:05", "x"):
        with pytest.raises(da.DesktopError):
            da.trash_info("/a", d)
    with pytest.raises(da.DesktopError):
        da.trash_info("rel", "2026-11-28T21:30:05")


def test_plan_delete():
    kw = dict(home="/home/anton", existing_trash_names=["a.txt"], now_iso="2026-11-28T21:30:05")
    p = da.plan_delete("/home/anton/docs/a.txt", **kw)
    t = "/home/anton/.local/share/Trash"
    assert p == {"action": "trash", "mkdirs": [f"{t}/files", f"{t}/info"], "move": ["/home/anton/docs/a.txt", f"{t}/files/a.txt.2"],
                 "info_path": f"{t}/info/a.txt.2.trashinfo", "info_content": da.trash_info("/home/anton/docs/a.txt", "2026-11-28T21:30:05")}
    s = da.plan_delete("/etc/ssh/sshd_config", **kw)
    assert s["action"] == "confirm-snapshot" and s["snapshot_first"] is True and CYR.search(s["reason"])
    assert s["argv"] == ["rm", "-r", "--", "/etc/ssh/sshd_config"] and "-f" not in s["argv"]
    for path in ("/", "/usr/bin", "/home/anton", "/home", "/boot/efi"):
        r = da.plan_delete(path, **kw)
        assert r["action"] == "refuse" and CYR.search(r["reason"])
    p2 = da.plan_delete("/tmp//x/../y.txt", home="/home/anton", existing_trash_names=[], now_iso="2026-11-28T21:30:05")
    assert p2["move"][0] == "/tmp/y.txt" and p2["move"][1].endswith("/files/y.txt")
    with pytest.raises(da.DesktopError):
        da.plan_delete("/tmp/a", home="/root", existing_trash_names=[], now_iso="2026-11-28T21:30:05")
    with pytest.raises(da.DesktopError):
        da.plan_delete("rel", **kw)


def test_place_icons():
    r = da.place_icons(["a", "b", "c"], width=300, height=300)
    assert r["a"] == {"col": 0, "row": 0, "x": 16, "y": 16}
    assert r["b"] == {"col": 0, "row": 1, "x": 16, "y": 120}
    # сетка 300x300: cols=(300-32)//96=2, rows=(300-32)//104=2
    assert r["c"] == {"col": 1, "row": 0, "x": 112, "y": 16}
    four = da.place_icons(["a", "b", "c", "d"], width=300, height=300)
    assert four["d"] == {"col": 1, "row": 1, "x": 112, "y": 120}
    with pytest.raises(da.DesktopError):
        da.place_icons(["a", "b", "c", "d", "e"], width=300, height=300)


def test_place_icons_existing():
    r = da.place_icons(["a", "b", "c"], width=300, height=300, existing={"b": (0, 0), "zzz": (1, 1)})
    assert r["b"]["col"] == 0 and r["b"]["row"] == 0
    assert (r["a"]["col"], r["a"]["row"]) == (0, 1) and (r["c"]["col"], r["c"]["row"]) == (1, 0)
    cells = {(v["col"], v["row"]) for v in r.values()}
    assert len(cells) == 3
    with pytest.raises(da.DesktopError):
        da.place_icons(["a", "b"], width=300, height=300, existing={"a": (0, 0), "b": (0, 0)})
    with pytest.raises(da.DesktopError):
        da.place_icons(["a"], width=300, height=300, existing={"a": (5, 5)})
    with pytest.raises(da.DesktopError):
        da.place_icons(["a", "a"], width=300, height=300)
    with pytest.raises(da.DesktopError):
        da.place_icons(["a"], width=100, height=300)
    assert da.place_icons([], width=300, height=300) == {}


THEME = {"background": "#0E1116", "foreground": "#e6edf3", "ansi": ["#%02x%02x%02x" % (i * 10, i * 5, i * 3) for i in range(16)]}


def test_foot_ini():
    ini = da.render_foot_ini(theme=THEME)
    lines = ini.splitlines()
    assert lines[0] == "[main]" and "font=JetBrains Mono:size=11" in lines and "pad=12x12" in lines
    assert lines.index("[colors]") > lines.index("pad=12x12")
    assert "background=0e1116" in lines and "foreground=e6edf3" in lines
    assert f"regular0={THEME['ansi'][0][1:]}" in lines and f"regular7={THEME['ansi'][7][1:]}" in lines
    assert f"bright0={THEME['ansi'][8][1:]}" in lines and f"bright7={THEME['ansi'][15][1:]}" in lines
    assert ini.endswith("\n") and "#" not in ini
    assert "font=Inter:size=9" in da.render_foot_ini(theme=THEME, font="Inter", size=9).splitlines()
    for kw in (dict(size=5), dict(size=33), dict(font="a\nb"), dict(font="a=b"), dict(theme={**THEME, "ansi": THEME["ansi"][:15]}),
               dict(theme={**THEME, "background": "red"}), dict(theme={"foreground": "#ffffff", "ansi": THEME["ansi"]})):
        with pytest.raises(da.DesktopError):
            da.render_foot_ini(**{"theme": THEME, **kw})


def test_terminal_argv():
    assert da.terminal_argv() == ["foot"]
    assert da.terminal_argv(cwd="/home/anton/../anton/docs/") == ["foot", "--working-directory", "/home/anton/docs"]
    assert da.terminal_argv(command=["htop"]) == ["foot", "--", "htop"]
    assert da.terminal_argv(cwd="/tmp", command=["sh", "-c", "ls"]) == ["foot", "--working-directory", "/tmp", "--", "sh", "-c", "ls"]
    for kw in (dict(cwd="rel"), dict(command=[]), dict(command=["a\x00b"])):
        with pytest.raises(da.DesktopError):
            da.terminal_argv(**kw)


@pytest.mark.parametrize("name,mime", [
    ("a.txt", "text/plain"), ("README.MD", "text/markdown"), ("x.json", "application/json"), ("s.py", "text/x-python"),
    ("run.sh", "application/x-shellscript"), ("p.PNG", "image/png"), ("p.jpeg", "image/jpeg"), ("p.jpg", "image/jpeg"),
    ("d.pdf", "application/pdf"), ("m.gguf", "application/x-gguf"), ("setup.exe", "application/vnd.microsoft.portable-executable"),
    ("i.msi", "application/x-msi"), ("a.tar.gz", "application/gzip"), ("noext", "application/octet-stream"),
    (".bashrc", "application/octet-stream"), ("x.unknown", "application/octet-stream"), ("a.", "application/octet-stream"),
])
def test_mime(name, mime):
    assert da.guess_mime(name) == mime


def test_pick_opener():
    assoc = {"text/plain": "aios-editor", "application/pdf": "aios-viewer"}
    assert da.pick_opener("a.txt", assoc) == "aios-editor"
    assert da.pick_opener("a.pdf", assoc) == "aios-viewer"
    assert da.pick_opener("setup.exe", assoc) == "aios-wine" and da.pick_opener("i.msi", {}) == "aios-wine"
    assert da.pick_opener("x.exe", {"application/vnd.microsoft.portable-executable": "custom"}) == "custom"
    assert da.pick_opener("p.png", assoc) == "ask" and da.pick_opener("noext", assoc) == "ask"

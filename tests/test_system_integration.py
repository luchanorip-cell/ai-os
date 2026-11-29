"""Интеграция в системе: память, aiosd_bg, тихий режим, e5 в установщике."""
import hashlib
import io
import json
import pathlib
import sys
import types

import pytest

from aios import embed_install, embed_provision as ep, iso_build, memory as mm

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts/build-image/rootfs/usr/lib/aios"


@pytest.fixture(scope="module")
def bg():
    sys.path.insert(0, str(LIB))
    try:
        import aiosd_bg
        yield aiosd_bg
    finally:
        sys.path.remove(str(LIB))


# --- страница «Память» поверх базы ----------------------------------------------------------
def test_memory_admin_roundtrip(tmp_path):
    st = mm.MemoryStore(str(tmp_path / "m.db"))
    a = st.add("fact", "Пользователь любит тёмную тему", {"source": "summary"}, ts=1000)
    b = st.add("event", "Открыто окно Writer", {"source": "watcher"}, ts=2000)
    st.add("chat", "привет", ts=3000)
    items = {i["id"]: i for i in st.admin_items()}
    assert items[a]["source"] == "summary" and items[b]["source"] == "watcher"
    assert st.admin_apply("pin", id=a) == 1
    assert [p["id"] for p in st.pinned()] == [a]
    assert st.admin_apply("edit", id=b, text="Открыт LibreOffice Writer") == 1
    assert any("LibreOffice" in i["text"] for i in st.admin_items())
    assert st.search("LibreOffice")  # FTS видит правку (триггер items_au)
    exported = st.admin_export()
    assert st.admin_apply("delete", ids=[b]) == 1
    assert b not in {i["id"] for i in st.admin_items()}
    rep = st.admin_import(exported, now=5000)
    assert isinstance(rep, dict)
    assert any(i["source"] == "import" for i in st.admin_items())
    st2 = mm.MemoryStore(str(tmp_path / "m.db"))
    assert st2.admin_stats(now=5000)["backend"] in ("sqlite-vec", "int8 (Python)")
    assert st2.admin_apply("forget_older", now=10 ** 9, days=1) >= 1
    assert all(i["pinned"] for i in st2.admin_items())  # закреплённые не забываются


# --- aiosd_bg ------------------------------------------------------------------------------
def test_effective_comm(bg):
    assert bg.effective_comm("python3", ["python3", "/usr/lib/aios-desktop/chat.py", "--panel"]) == "aios-panel"
    assert bg.effective_comm("python3", ["python3", "/usr/lib/aios-desktop/askbar.py"]) == "aios-askbar"
    assert bg.effective_comm("python3", ["/usr/bin/python3", "-u", "/x/aiosd.py"]) == "aiosd"
    assert bg.effective_comm("labwc", ["labwc"]) == "labwc"
    assert bg.effective_comm("python3", ["python3", "other.py"]) == "python3"


def test_read_events_keeps_last_session(bg):
    ev = bg.read_events("aiosd 3.0\ngui-start 5.0\nsession-sh 5.2\nlabwc 6.0\nmusor\n"
                        "gui-start 50.0\nsession-sh 50.1\nlabwc 51.0\npanel 53.5\n")
    names = [n for n, _ in ev]
    assert names == ["aiosd", "gui-start", "session-sh", "labwc", "panel"]
    assert dict(ev)["labwc"] == 51.0


def test_render_perf(bg):
    txt = bg.render_perf({"cgroups": {"cgroups": True, "groups": {"aios-ui": 3}}, "cpu_weight": {"aios-ui": 800},
                          "timeline": {"total_ms": 4200, "steps": [{"name": "labwc", "ms": 900}]},
                          "frames": {"frames": 180, "fps": 59.8, "p50_ms": 16.7, "p95_ms": 18.0, "max_ms": 40.0,
                                     "jank": 1}})
    assert "aios-ui=800" in txt and "4200 ms" in txt and "59.8 fps" in txt


class _D:
    def __init__(self, out: str):
        self.events = []
        self.perf_first_window = False
        self.tools_obj = types.SimpleNamespace(
            _wl=lambda argv: types.SimpleNamespace(returncode=0, stdout=out.encode()))

    def lang(self):
        return "ru"

    def remember(self, kind, text, **meta):
        self.events.append((kind, text, meta))


def test_watch_records_foreign_apps(bg, monkeypatch, tmp_path):
    monkeypatch.setattr(bg, "EVENTS", str(tmp_path / "ev"))
    wins = [{"identifier": "a1", "app-id": "libreoffice-writer", "title": "Документ1 — LibreOffice Writer"},
            {"identifier": "b2", "app-id": "aios-panel", "title": "ИИ-ОС"}]
    d = _D(json.dumps({"toplevels": wins}))
    w = bg.Watch(d)
    w.tick(now=100.0)
    assert d.perf_first_window
    kinds = [(k, m.get("source"), m.get("app_id")) for k, _, m in d.events]
    assert ("event", "watcher", "libreoffice-writer") in kinds
    assert all(m.get("app_id") != "aios-panel" for _, _, m in d.events)


# --- тихий режим и картинки в истории -------------------------------------------------------------
def test_strip_images_and_quiet_prefix():
    sys.path.insert(0, str(LIB))
    try:
        src = (LIB / "aiosd.py").read_text()
    finally:
        sys.path.remove(str(LIB))
    assert 'QUIET_PREFIX = "@svc "' in src
    ns: dict = {}
    start = src.index("def strip_images(")
    end = src.index("\n\n\n", start)
    exec(src[start:end], ns)
    hist = [{"role": "user", "content": [{"type": "text", "text": "что на экране?"},
                                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]},
            {"role": "assistant", "content": "окно"}]
    out = ns["strip_images"](hist)
    assert "base64" not in json.dumps(out, ensure_ascii=False)
    assert out[1] == hist[1]


# --- e5 в установщике ------------------------------------------------------------------------
def test_install_from_iso(tmp_path):
    iso, models = tmp_path / "iso", tmp_path / "models"
    (iso / "models/embed").mkdir(parents=True)
    data = b"gguf-fake" * 1000
    (iso / ep.ISO_PATH).write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    got = []
    r = embed_install.install_from_iso(str(iso), str(models), free_bytes=10 ** 10, expected=sha,
                                       progress=lambda d, t: got.append((d, t)))
    assert r["action"] == "copy" and pathlib.Path(r["path"]).read_bytes() == data and got[-1] == (len(data), len(data))
    r2 = embed_install.install_from_iso(str(iso), str(models), free_bytes=10 ** 10, expected=sha)
    assert r2["reason"] == "уже установлена"
    bad = embed_install.install_from_iso(str(iso), str(tmp_path / "m2"), free_bytes=10 ** 10, expected="0" * 64)
    assert bad["action"] == "skip" and not (tmp_path / "m2/embed" / ep.EMBED_FILE).exists()
    none = embed_install.install_from_iso(str(tmp_path / "noiso"), str(models / "x"), free_bytes=10 ** 10)
    assert none["action"] == "skip"
    low = embed_install.install_from_iso(str(iso), str(tmp_path / "m3"), free_bytes=100, expected=sha)
    assert low["reason"] == "мало места"
    cfg = ep.config_patch({"memory": {"enabled": True}}, "/models/embed/" + ep.EMBED_FILE)
    assert cfg["memory"]["embed_model"].endswith(ep.EMBED_FILE) and cfg["memory"]["embeddings"] is True


class _Resp(io.BytesIO):
    def __init__(self, data, headers):
        super().__init__(data)
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_resumes_with_range(tmp_path):
    data = bytes(range(256)) * 400
    sha = hashlib.sha256(data).hexdigest()
    dst = tmp_path / "embed" / ep.EMBED_FILE
    dst.parent.mkdir()
    (tmp_path / "embed" / (ep.EMBED_FILE + ".part")).write_bytes(data[:5000])
    seen = []

    def opener(req, timeout=60):
        rng = req.headers.get("Range")
        seen.append(rng)
        if len(seen) == 1:
            raise OSError("обрыв")
        start = int(rng.split("=")[1].rstrip("-"))
        return _Resp(data[start:], {"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}"})

    out = embed_install.download(str(dst), urls=["https://a.example/e5.gguf"], expected=sha, opener=opener)
    assert pathlib.Path(out).read_bytes() == data and seen == ["bytes=5000-", "bytes=5000-"]


def test_iso_build_embed_step(tmp_path):
    inputs = {k: str(tmp_path / k) for k in ("grub_efi", "kernel", "initramfs", "payload_tar", "payload_efi",
                                              "models_dir")}
    base = iso_build.plan_build(variant="lite", version="1.0.0", workdir=str(tmp_path / "w"),
                                output_dir=str(tmp_path / "o"), inputs=inputs)
    assert not any("models/embed" in " ".join(s) for s in base)
    inputs["embed_model"] = str(tmp_path / ep.EMBED_FILE)
    steps = iso_build.plan_build(variant="lite", version="1.0.0", workdir=str(tmp_path / "w"),
                                 output_dir=str(tmp_path / "o"), inputs=inputs)
    assert any(s[0] == "install" and s[-1].endswith("models/embed/" + ep.EMBED_FILE) for s in steps)


# --- live с рабочим столом -------------------------------------------------------------------
def test_live_boot_shell():
    from aios import live_boot as L
    s = L.shell("quiet aios.mode=live", ram_mb=4096, iso_mb=900, sqfs_exists=True)
    assert "LIVE_GUI=1" in s and "mount -t overlay" in s and "adduser -D -u 1000" in s
    t = L.shell("aios.mode=live aios.toram", ram_mb=8192, iso_mb=900, sqfs_exists=True, root="/tmp/x")
    assert "cp /tmp/x/run/aios/iso/sysroot.sqfs /tmp/x/run/aios/sysroot.sqfs" in t and "/tmp/x/tmp/x" not in t
    assert "LIVE_GUI=0" in L.shell("aios.mode=live", ram_mb=1024, iso_mb=900, sqfs_exists=True)
    assert "нет sysroot.sqfs" in L.shell("aios.mode=live", ram_mb=4096, iso_mb=900, sqfs_exists=False)


def test_iso_build_sysroot_step(tmp_path):
    inputs = {k: str(tmp_path / k) for k in ("grub_efi", "kernel", "initramfs", "payload_tar", "payload_efi",
                                              "models_dir")}
    inputs["sysroot_sqfs"] = str(tmp_path / "s.sqfs")
    steps = iso_build.plan_build(variant="lite", version="1.0.0", workdir=str(tmp_path / "w"),
                                 output_dir=str(tmp_path / "o"), inputs=inputs)
    assert any(s[0] == "install" and s[-1].endswith("tree/sysroot.sqfs") for s in steps)

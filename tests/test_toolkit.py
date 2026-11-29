import copy
import json
import re

import pytest

from aios import toolkit as tk

CYR = re.compile("[А-Яа-яЁё]")

TABLE = {
    "files_list": ("files", "safe", False), "files_read": ("files", "safe", False), "files_search": ("files", "safe", False),
    "files_diff": ("files", "safe", False), "files_write": ("files", "moderate", False), "files_delete": ("files", "dangerous", True),
    "process_list": ("process", "safe", False), "process_kill": ("process", "dangerous", False),
    "service_status": ("service", "safe", False), "service_restart": ("service", "moderate", True),
    "net_info": ("network", "safe", False), "net_ping": ("network", "safe", False), "net_connections": ("network", "safe", False),
    "net_configure": ("network", "dangerous", True), "pkg_search": ("packages", "safe", False),
    "pkg_install": ("packages", "moderate", True), "pkg_remove": ("packages", "dangerous", True),
    "gui_screenshot": ("gui", "safe", False), "gui_windows": ("gui", "safe", False), "gui_input": ("gui", "moderate", False),
    "logs_tail": ("logs", "safe", False), "logs_search": ("logs", "safe", False), "snapshot_list": ("snapshots", "safe", False),
    "snapshot_create": ("snapshots", "safe", False), "snapshot_rollback": ("snapshots", "dangerous", True),
    "settings_get": ("settings", "safe", False), "settings_set": ("settings", "moderate", True),
    "hw_info": ("hardware", "safe", False), "hw_sensors": ("hardware", "safe", False), "system_whoami": ("system", "safe", False),
    "gui_window_action": ("gui", "moderate", False), "memory_search": ("memory", "safe", False),
    "memory_save": ("memory", "moderate", False), "task_queue_add": ("memory", "safe", False),
    "task_queue_list": ("memory", "safe", False), "desktop_widget": ("gui", "safe", False),
    "self_improve_propose": ("system", "moderate", False), "self_improve_apply": ("system", "dangerous", False),
    "self_improve_rollback": ("system", "dangerous", True), "self_improve_list": ("system", "safe", False),
}
PROPS = {
    "files_list": ({"path", "show_hidden"}, ["path"]), "files_read": ({"path", "offset", "max_bytes"}, ["path"]),
    "files_search": ({"root", "pattern", "glob", "max_results"}, ["root", "pattern"]), "files_diff": ({"path_a", "path_b", "context"}, ["path_a", "path_b"]),
    "files_write": ({"path", "content", "mode"}, ["path", "content"]), "files_delete": ({"path", "recursive"}, ["path"]),
    "process_list": ({"filter", "limit"}, []), "process_kill": ({"pid", "signal"}, ["pid"]),
    "service_status": ({"name"}, ["name"]), "service_restart": ({"name"}, ["name"]),
    "net_info": (set(), []), "net_ping": ({"host", "count"}, ["host"]), "net_connections": ({"state"}, []),
    "net_configure": ({"interface", "mode", "address", "gateway", "dns"}, ["interface", "mode"]),
    "pkg_search": ({"query"}, ["query"]), "pkg_install": ({"packages"}, ["packages"]), "pkg_remove": ({"packages"}, ["packages"]),
    "gui_screenshot": ({"window_id", "format"}, []), "gui_windows": (set(), []),
    "gui_input": ({"action", "text", "key", "x", "y", "button"}, ["action"]),
    "logs_tail": ({"source", "lines"}, []), "logs_search": ({"query", "source", "since", "max_results"}, ["query"]),
    "snapshot_list": ({"limit"}, []), "snapshot_create": ({"label", "description"}, ["label"]), "snapshot_rollback": ({"label", "reboot"}, ["label"]),
    "settings_get": ({"key"}, ["key"]), "settings_set": ({"key", "value"}, ["key", "value"]),
    "hw_info": ({"section"}, []), "hw_sensors": (set(), []), "system_whoami": ({"topic"}, []),
    "gui_window_action": ({"action", "window"}, ["action", "window"]), "memory_search": ({"query", "kind", "limit", "scope"}, ["query"]),
    "memory_save": ({"text"}, ["text"]), "task_queue_add": ({"items"}, ["items"]), "task_queue_list": (set(), []),
    "desktop_widget": ({"action", "items", "corner", "interval"}, []),
    "self_improve_propose": ({"title", "reason", "changes"}, ["title", "changes"]),
    "self_improve_apply": ({"id"}, ["id"]), "self_improve_rollback": ({"id"}, ["id"]), "self_improve_list": ({"id"}, []),
}


@pytest.fixture(scope="module")
def reg():
    return tk.default_registry()


def test_constants():
    assert tk.RISKS == ("safe", "moderate", "dangerous")
    assert tk.CATEGORIES == ("files", "process", "service", "network", "packages", "gui", "logs", "snapshots", "settings", "hardware", "system", "memory")
    assert "/etc" in tk.SYSTEM_PATH_PREFIXES and "/proc" in tk.DENY_WRITE_PREFIXES and tk.SECRET_KEY_PARTS == ("token", "password", "passwd", "secret", "api_key", "apikey", "private_key")


def test_default_registry_table(reg):
    assert set(reg.names()) == set(TABLE) and len(reg.names()) == 40
    for name, (cat, risk, snap) in TABLE.items():
        s = reg.get(name)
        assert (s["category"], s["risk"], s["snapshot_first"], s["lab_only"]) == (cat, risk, snap, False), name
        assert CYR.search(s["description"]), name
        assert tk.validate_schema(s["parameters"]) == [], name
        props, required = PROPS[name]
        assert set(s["parameters"]["properties"]) == props, name
        assert sorted(s["parameters"].get("required", [])) == sorted(required), name
        assert s["parameters"]["additionalProperties"] is False


def test_default_param_details(reg):
    p = lambda n, k: reg.get(n)["parameters"]["properties"][k]
    assert p("files_read", "max_bytes") == {**p("files_read", "max_bytes"), "type": "integer", "minimum": 1, "maximum": 1048576, "default": 65536}
    assert p("process_kill", "signal")["enum"] == ["TERM", "KILL", "HUP"] and p("process_kill", "pid")["minimum"] == 2
    assert p("files_write", "mode")["default"] == "overwrite" and p("files_write", "content")["maxLength"] == 1000000
    assert p("pkg_install", "packages")["type"] == "array" and p("pkg_install", "packages")["minItems"] == 1 and p("pkg_install", "packages")["maxItems"] == 20
    assert p("net_configure", "dns")["maxItems"] == 3 and p("snapshot_create", "label")["pattern"] == "^[A-Za-z0-9._-]{1,64}$"
    assert p("gui_input", "action")["enum"] == ["type", "key", "click", "move", "scroll"]
    assert p("logs_tail", "source")["enum"] == ["kernel", "aiosd", "engine", "system"]
    for n in reg.names():
        for k, v in reg.get(n)["parameters"]["properties"].items():
            assert v["description"].strip(), (n, k)


def test_validate_schema_ok_and_errors():
    good = {"type": "object", "properties": {"a": {"type": "integer", "description": "d", "minimum": 1, "maximum": 5, "default": 2},
                                              "b": {"type": "array", "description": "d", "items": {"type": "string"}, "minItems": 1}},
            "required": ["a"], "additionalProperties": False}
    assert tk.validate_schema(good) == []

    def bad(mut):
        s = copy.deepcopy(good)
        mut(s)
        errs = tk.validate_schema(s)
        assert errs and all(isinstance(e, str) and CYR.search(e) for e in errs)
        return errs

    bad(lambda s: s.update(type="array"))
    bad(lambda s: s.pop("additionalProperties"))
    bad(lambda s: s.update(additionalProperties=True))
    bad(lambda s: s.update(required=["zzz"]))
    bad(lambda s: s["properties"]["a"].pop("description"))
    bad(lambda s: s["properties"]["a"].update(description=""))
    bad(lambda s: s["properties"]["a"].update(type="date"))
    bad(lambda s: s["properties"]["a"].update(foo=1))
    bad(lambda s: s["properties"]["a"].update(minimum=9))
    bad(lambda s: s["properties"]["a"].update(default=99))
    bad(lambda s: s["properties"]["a"].update(default="x"))
    bad(lambda s: s["properties"]["a"].update(enum=[]))
    bad(lambda s: s["properties"]["b"].pop("items"))
    bad(lambda s: s["properties"]["b"].update(minItems=5, maxItems=2))
    bad(lambda s: s["properties"].update(c={"type": "string", "description": "d", "pattern": "(["}))
    bad(lambda s: s["properties"].update(c={"type": "string", "description": "d", "minLength": 5, "maxLength": 1}))
    errs = bad(lambda s: s["properties"]["a"].update(foo=1))
    assert any("parameters.a" in e or "a" in e for e in errs)
    nested = {"type": "object", "properties": {"o": {"type": "object", "description": "d", "properties": {"x": {"type": "string", "description": "d"}},
                                                      "additionalProperties": False}}, "additionalProperties": False}
    assert tk.validate_schema(nested) == []
    nested["properties"]["o"]["additionalProperties"] = True
    assert tk.validate_schema(nested)


SCHEMA = {"type": "object", "properties": {
    "n": {"type": "integer", "description": "d", "minimum": 1, "maximum": 10},
    "f": {"type": "number", "description": "d"},
    "s": {"type": "string", "description": "d", "minLength": 2, "maxLength": 5, "pattern": "^[a-z]+$"},
    "e": {"type": "string", "description": "d", "enum": ["a", "b"]},
    "b": {"type": "boolean", "description": "d"},
    "l": {"type": "array", "description": "d", "items": {"type": "integer"}, "minItems": 1, "maxItems": 2},
    "o": {"type": "object", "description": "d", "properties": {"x": {"type": "string", "description": "d"}}, "required": ["x"], "additionalProperties": False},
}, "required": ["n"], "additionalProperties": False}


@pytest.mark.parametrize("args", [
    {"n": 1}, {"n": 10, "f": 1}, {"n": 5, "f": 1.5}, {"n": 5, "s": "ab"}, {"n": 5, "e": "a"}, {"n": 5, "b": True},
    {"n": 5, "l": [1, 2]}, {"n": 5, "o": {"x": "y"}},
])
def test_validate_args_ok(args):
    assert tk.validate_args(SCHEMA, args) == []


@pytest.mark.parametrize("args", [
    {}, {"n": 0}, {"n": 11}, {"n": True}, {"n": 1.0}, {"n": "1"}, {"n": 1, "f": True}, {"n": 1, "f": "x"}, {"n": 1, "zzz": 1},
    {"n": 1, "s": "a"}, {"n": 1, "s": "abcdef"}, {"n": 1, "s": "AB"}, {"n": 1, "s": 5}, {"n": 1, "e": "c"}, {"n": 1, "b": 1},
    {"n": 1, "l": []}, {"n": 1, "l": [1, 2, 3]}, {"n": 1, "l": ["a"]}, {"n": 1, "l": "x"}, {"n": 1, "o": {}}, {"n": 1, "o": {"x": 1}},
    {"n": 1, "o": {"x": "y", "z": 1}}, "str", None, [], 5,
])
def test_validate_args_bad(args):
    errs = tk.validate_args(SCHEMA, args)
    assert errs and all(isinstance(e, str) and CYR.search(e) for e in errs)


def test_validate_args_paths():
    errs = tk.validate_args(SCHEMA, {"n": 1, "l": [1, "a"]})
    assert any("l[1]" in e for e in errs)
    errs = tk.validate_args(SCHEMA, {"n": 1, "o": {"x": 5}})
    assert any("x" in e for e in errs)


def test_apply_defaults(reg):
    spec = reg.get("files_read")
    a = {"path": "/x"}
    r = tk.apply_defaults(spec["parameters"], a)
    assert r == {"path": "/x", "offset": 0, "max_bytes": 65536} and a == {"path": "/x"}
    r = tk.apply_defaults(spec["parameters"], {"path": "/x", "offset": 5})
    assert r["offset"] == 5
    r = tk.apply_defaults(reg.get("net_info")["parameters"], {})
    assert r == {}


def spec(**o):
    s = {"name": "demo_tool", "description": "Тестовый инструмент", "category": "files", "risk": "safe",
         "parameters": {"type": "object", "properties": {"x": {"type": "string", "description": "d"}}, "required": ["x"], "additionalProperties": False}}
    s.update(o)
    return s


def test_registry_register_and_get():
    r = tk.Registry()
    r.register(spec())
    got = r.get("demo_tool")
    assert got["snapshot_first"] is False and got["lab_only"] is False
    got["risk"] = "dangerous"
    assert r.get("demo_tool")["risk"] == "safe"
    r.register(spec(name="b_tool", category="logs", risk="moderate"))
    r.register(spec(name="a_tool", category="logs", risk="safe"))
    assert r.names() == ["demo_tool", "b_tool", "a_tool"]
    assert [s["name"] for s in r.list(category="logs")] == ["b_tool", "a_tool"]
    assert [s["name"] for s in r.list(risk="safe")] == ["demo_tool", "a_tool"]
    assert [s["name"] for s in r.list(category="logs", risk="safe")] == ["a_tool"]
    with pytest.raises(tk.ToolkitError):
        r.get("nope")


@pytest.mark.parametrize("mut", [
    dict(name="Bad-Name"), dict(name="1abc"), dict(name=""), dict(name="x" * 65), dict(description=""), dict(category="misc"), dict(risk="scary"),
    dict(parameters={"type": "object"}), dict(snapshot_first="yes"), dict(lab_only=1),
])
def test_registry_register_bad(mut):
    with pytest.raises(tk.ToolkitError):
        tk.Registry().register(spec(**mut))


def test_registry_duplicate():
    r = tk.Registry()
    r.register(spec())
    with pytest.raises(tk.ToolkitError):
        r.register(spec())


def test_openai_export(reg):
    t = reg.to_openai_tools()
    assert len(t) == 40 and t[0]["type"] == "function"
    assert [x["function"]["name"] for x in t] == reg.names()
    f = t[reg.names().index("files_read")]["function"]
    assert set(f) == {"name", "description", "parameters"} and f["parameters"] == reg.get("files_read")["parameters"]
    for x in t:
        assert re.fullmatch("[a-z][a-z0-9_]{0,63}", x["function"]["name"])
    json.dumps(t)


def test_export_schemas(reg):
    s = tk.export_schemas(reg)
    d = json.loads(s)
    assert [x["name"] for x in d] == reg.names() and s == tk.export_schemas(reg)


def test_decide_basic(reg):
    d = tk.decide(reg, "files_read", {"path": "/etc/hostname"})
    assert d == {"allowed": True, "needs_confirmation": False, "snapshot_first": False, "risk": "safe", "reasons": [], "errors": []}
    d = tk.decide(reg, "files_write", {"path": "/home/anton/a.txt", "content": "x"})
    assert d["allowed"] and d["needs_confirmation"] is True and d["snapshot_first"] is False and d["risk"] == "moderate"
    d = tk.decide(reg, "files_write", {"path": "/home/anton/a.txt", "content": "x"}, settings={"auto_approve_moderate": True})
    assert d["allowed"] and d["needs_confirmation"] is False
    d = tk.decide(reg, "files_delete", {"path": "/home/anton/a.txt"}, settings={"auto_approve_moderate": True})
    assert d["needs_confirmation"] is True and d["snapshot_first"] is True and d["risk"] == "dangerous"
    d = tk.decide(reg, "pkg_install", {"packages": ["htop"]}, settings={"auto_approve_moderate": True})
    assert d["needs_confirmation"] is False and d["snapshot_first"] is True
    d = tk.decide(reg, "process_kill", {"pid": 1234})
    assert d["needs_confirmation"] is True and d["snapshot_first"] is False


def test_decide_denied(reg):
    d = tk.decide(reg, "no_such_tool", {})
    assert d["allowed"] is False and d["risk"] is None and d["reasons"] and all(CYR.search(r) for r in d["reasons"])
    assert d["needs_confirmation"] is False and d["snapshot_first"] is False
    d = tk.decide(reg, "files_read", {})
    assert d["allowed"] is False and d["errors"] and d["needs_confirmation"] is False
    d = tk.decide(reg, "files_read", {"path": "/x", "max_bytes": 0})
    assert d["allowed"] is False and d["errors"]
    for path in ("/proc/1/mem", "/sys/kernel/x", "/dev/sda", "/boot/efi/EFI/BOOT/BOOTX64.EFI", "/proc", "/tmp/../proc/x", "relative/x"):
        d = tk.decide(reg, "files_write", {"path": path, "content": "x"})
        assert d["allowed"] is False and d["reasons"], path
    assert tk.decide(reg, "files_read", {"path": "/proc/cpuinfo"})["allowed"] is True


def test_decide_lab_only():
    r = tk.Registry()
    r.register(spec(name="kmod_load", lab_only=True, risk="dangerous"))
    d = tk.decide(r, "kmod_load", {"x": "a"})
    assert d["allowed"] is False and d["reasons"]
    d = tk.decide(r, "kmod_load", {"x": "a"}, settings={"lab": True})
    assert d["allowed"] is True and d["needs_confirmation"] is True


def test_decide_system_path_escalation(reg):
    for path in ("/etc/ssh/sshd_config", "/boot/loader.conf", "/usr/bin/x", "/aios/x", "/var/lib/x", "/etc/../etc/passwd"):
        d = tk.decide(reg, "files_write", {"path": path, "content": "x"}, settings={"auto_approve_moderate": True})
        assert d["allowed"] and d["needs_confirmation"] is True and d["snapshot_first"] is True and d["reasons"], path
    d = tk.decide(reg, "files_write", {"path": "/home/a/etc/x", "content": "x"}, settings={"auto_approve_moderate": True})
    assert d["needs_confirmation"] is False and d["snapshot_first"] is False
    d = tk.decide(reg, "files_read", {"path": "/etc/passwd"})
    assert d["needs_confirmation"] is False and d["snapshot_first"] is False


def test_render_confirmation(reg):
    text = tk.render_confirmation(reg, "files_write", {"path": "/etc/x", "content": "hello"}, snapshot_first=True)
    lines = text.splitlines()
    assert lines[0] == f"Подтвердите действие: {reg.get('files_write')['description']}"
    assert "Инструмент: files_write" in lines and "Риск: умеренное" in lines and "Параметры:" in lines
    assert "  path: /etc/x" in lines and "  content: hello" in lines
    assert lines[-1] == "Перед выполнением будет создан снапшот."
    t2 = tk.render_confirmation(reg, "settings_set", {"key": "engine.api_token", "value": "SECRETVALUE"}, snapshot_first=False)
    assert "SECRETVALUE" not in t2 and "  value: ***" in t2 and "  key: engine.api_token" in t2 and "Перед выполнением" not in t2
    t2b = tk.render_confirmation(reg, "settings_set", {"key": "ui.theme", "value": "dark"}, snapshot_first=False)
    assert "  value: dark" in t2b
    t3 = tk.render_confirmation(reg, "settings_set", {"key": "x", "api_KEY_token": "abc", "Password": "p", "private_key": "pk"}, snapshot_first=False)
    assert "  api_KEY_token: ***" in t3 and "  Password: ***" in t3 and "  private_key: ***" in t3 and "abc" not in t3
    t4 = tk.render_confirmation(reg, "files_write", {"path": "/a", "content": "z" * 500}, snapshot_first=False)
    line = next(l for l in t4.splitlines() if l.startswith("  content: "))
    assert line == "  content: " + "z" * 200 + "…"
    assert "Риск: опасное" in tk.render_confirmation(reg, "files_delete", {"path": "/a"}, snapshot_first=True).splitlines()
    with pytest.raises(tk.ToolkitError):
        tk.render_confirmation(reg, "zzz", {}, snapshot_first=False)


class Rec:
    def __init__(self, answer=True, fail=False):
        self.events, self.answer, self.fail = [], answer, fail

    def confirm(self, prompt):
        self.events.append(("confirm", prompt))
        return self.answer

    def snapshot(self, label):
        self.events.append(("snapshot", label))

    def handler(self, args):
        self.events.append(("handler", dict(args)))
        if self.fail:
            raise RuntimeError("boom")
        return {"done": True}


def run(reg, name, args, rec, settings=None, handlers=True):
    h = {name: rec.handler} if handlers else {}
    return tk.dispatch(reg, {"name": name, "arguments": args}, h, settings=settings, confirm=rec.confirm, snapshot=rec.snapshot)


def test_dispatch_safe(reg):
    rec = Rec()
    r = run(reg, "files_read", {"path": "/x"}, rec)
    assert r["ok"] and r["status"] == "done" and r["result"] == {"done": True}
    assert rec.events == [("handler", {"path": "/x", "offset": 0, "max_bytes": 65536})]
    assert r["audit"] == {"name": "files_read", "risk": "safe", "confirmed": False, "snapshot": None}


def test_dispatch_dangerous_order(reg):
    rec = Rec()
    r = run(reg, "files_delete", {"path": "/home/a/x"}, rec)
    assert r["ok"] and [e[0] for e in rec.events] == ["confirm", "snapshot", "handler"]
    assert rec.events[1] == ("snapshot", "before-files_delete") and "Подтвердите действие" in rec.events[0][1]
    assert rec.events[2][1] == {"path": "/home/a/x", "recursive": False}
    assert r["audit"] == {"name": "files_delete", "risk": "dangerous", "confirmed": True, "snapshot": "before-files_delete"}


def test_dispatch_declined_denied_missing(reg):
    rec = Rec(answer=False)
    r = run(reg, "files_delete", {"path": "/home/a/x"}, rec)
    assert r["ok"] is False and r["status"] == "declined" and [e[0] for e in rec.events] == ["confirm"]
    rec = Rec()
    r = run(reg, "files_delete", {"path": "/proc/1"}, rec)
    assert r["ok"] is False and r["status"] == "denied" and rec.events == [] and "audit" not in r
    r = run(reg, "files_read", {}, rec)
    assert r["status"] == "denied" and r["errors"] and rec.events == []
    r = run(reg, "zzz", {}, rec)
    assert r["status"] == "denied"
    r = run(reg, "files_read", {"path": "/x"}, rec, handlers=False)
    assert r["ok"] is False and r["status"] == "no-handler"


def test_dispatch_error_after_snapshot(reg):
    rec = Rec(fail=True)
    r = run(reg, "pkg_install", {"packages": ["htop"]}, rec)
    assert r["ok"] is False and r["status"] == "error" and "boom" in r["error"]
    assert [e[0] for e in rec.events] == ["confirm", "snapshot", "handler"]
    assert r["audit"]["snapshot"] == "before-pkg_install" and r["audit"]["confirmed"] is True


def test_dispatch_auto_approve_and_system_escalation(reg):
    rec = Rec()
    r = run(reg, "files_write", {"path": "/home/a/x", "content": "c"}, rec, settings={"auto_approve_moderate": True})
    assert [e[0] for e in rec.events] == ["handler"] and r["audit"]["confirmed"] is False
    rec = Rec()
    r = run(reg, "files_write", {"path": "/etc/x", "content": "c"}, rec, settings={"auto_approve_moderate": True})
    assert [e[0] for e in rec.events] == ["confirm", "snapshot", "handler"]
    assert r["audit"]["snapshot"] == "before-files_write"


def test_dispatch_secrets_not_in_audit(reg):
    rec = Rec()
    r = run(reg, "settings_set", {"key": "engine.token", "value": "TOPSECRET123"}, rec)
    assert "TOPSECRET123" not in json.dumps(r) and "TOPSECRET123" not in rec.events[0][1]

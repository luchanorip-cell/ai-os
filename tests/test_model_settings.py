import json
import re

import pytest

from aios import model_settings as ms

CYR = re.compile("[А-Яа-яЁё]")
TOKEN = "fake-token-for-tests-" + "0" * 16 + "cdef"  # не настоящий ключ


def test_constants():
    assert ms.NEXT_ID == "qwen3-next-80b-a3b" and ms.SMALL_ID == "qwen3-8b"
    assert ms.MODEL_FILES == {"qwen3-next-80b-a3b": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf", "qwen3-8b": "Qwen3-8B-Q4_K_M.gguf"}
    assert ms.TOKEN_PATH == "/etc/aios/secrets/engine-token" and ms.SECRETS_DIR == "/etc/aios/secrets" and ms.MODELS_DIR == "/models"


@pytest.mark.parametrize("src,exp", [
    ("https://API.Example.com", "https://api.example.com/v1"),
    ("  https://api.example.com/v1/  ", "https://api.example.com/v1"),
    ("http://192.168.1.5:8080/v1/", "http://192.168.1.5:8080/v1"),
    ("http://localhost:8080", "http://localhost:8080/v1"),
    ("http://127.0.0.1:1234/", "http://127.0.0.1:1234/v1"),
    ("http://[::1]:8080/v1", "http://[::1]:8080/v1"),
    ("http://nas.local/v1", "http://nas.local/v1"),
    ("http://10.0.0.7/openai", "http://10.0.0.7/openai"),
    ("https://example.com/custom/path", "https://example.com/custom/path"),
])
def test_url_ok(src, exp):
    assert ms.validate_api_url(src) == exp


@pytest.mark.parametrize("bad", ["http://example.com/v1", "ftp://x.com", "https://u:p@x.com", "https://x.com/v1?key=1",
                                 "https://x.com/v1#a", "", "https://", "not a url", "http://8.8.8.8/v1", "//x.com"])
def test_url_bad(bad):
    with pytest.raises(ms.SettingsError):
        ms.validate_api_url(bad)


def test_url_http_public_message_ru():
    with pytest.raises(ms.SettingsError) as e:
        ms.validate_api_url("http://example.com/v1")
    assert CYR.search(str(e.value))


def test_token_validation_and_mask():
    assert ms.validate_token(TOKEN) == TOKEN
    for bad in ("", "short", "has space 12345", "tab\t1234567", "кириллица12345", "x" * 513, "line\n12345678"):
        with pytest.raises(ms.SettingsError) as e:
            ms.validate_token(bad)
        assert bad.strip() == "" or bad not in str(e.value)
    assert ms.mask_token(TOKEN) == "••••cdef"
    assert ms.mask_token("abcdefghijkl") == "••••ijkl"
    assert ms.mask_token("abcdefghijk") == "••••"
    assert ms.mask_token("") == ""
    assert TOKEN[:-4] not in ms.mask_token(TOKEN)


def test_redact():
    t = f"curl -H 'Authorization: Bearer {TOKEN}' x --token {TOKEN}2 --token=abc12345 raw={TOKEN}"
    r = ms.redact_text(t, [TOKEN])
    assert TOKEN not in r and "abc12345" not in r and r.count("***") >= 3
    assert ms.redact_text("authorization: bearer ZZZ999") == "authorization: bearer ***"
    assert ms.redact_text("nothing here", [""]) == "nothing here"
    assert ms.redact_text("a b", None) == "a b"


def test_plan_store_token():
    p = ms.plan_store_token(TOKEN)
    assert p == {"path": "/etc/aios/secrets/engine-token", "content": TOKEN + "\n", "mode": 0o600, "dir_mode": 0o700, "owner": "root", "group": "root"}
    assert ms.plan_store_token(TOKEN, "/etc/aios/secrets/other")["path"].endswith("/other")
    for bad in ("/etc/passwd", "/etc/aios/secrets/../x", "relative", "/etc/aios/secrets"):
        with pytest.raises(ms.SettingsError):
            ms.plan_store_token(TOKEN, bad)
    with pytest.raises(ms.SettingsError):
        ms.plan_store_token("x")


def test_render_engine_config():
    n = ms.render_engine_config("next")
    assert n == {"engine": {"backend": "builtin", "model_file": "Qwen3-Next-80B-A3B-Instruct-Q4_K_M.gguf", "models_dir": "/models"}}
    s = ms.render_engine_config("small")
    assert s["engine"]["model_file"] == "Qwen3-8B-Q4_K_M.gguf"
    c = ms.render_engine_config("custom", custom_url="https://API.x.com")
    assert c == {"engine": {"backend": "openai", "base_url": "https://api.x.com/v1", "token_file": "/etc/aios/secrets/engine-token"}}
    c2 = ms.render_engine_config("custom", custom_url="https://a.com/v1", token_file="/etc/aios/secrets/t2")
    assert c2["engine"]["token_file"] == "/etc/aios/secrets/t2"
    assert TOKEN not in json.dumps(c2)
    for kw in (dict(choice="custom"), dict(choice="custom", custom_url="https://a.com", token_file="/tmp/t"), dict(choice="gpt")):
        with pytest.raises(ms.SettingsError):
            ms.render_engine_config(**kw)


def test_plan_switch():
    p = ms.plan_switch("small", "custom", snapshot_label="model-switch-1")
    assert p["noop"] is False
    assert [s["op"] for s in p["steps"]] == ["snapshot", "write-config", "restart-engine", "healthcheck"]
    assert p["steps"][0]["label"] == "model-switch-1"
    assert p["rollback"] == [{"op": "rollback-to", "label": "model-switch-1"}, {"op": "restart-engine"}]
    n = ms.plan_switch("small", "next", snapshot_label="x")
    assert [s["op"] for s in n["steps"]] == ["snapshot", "check-resources", "write-config", "restart-engine", "healthcheck"]
    assert ms.plan_switch("next", "next", snapshot_label="x") == {"noop": True, "steps": [], "rollback": []}
    for kw in (dict(current="a", target="next", snapshot_label="x"), dict(current="next", target="small", snapshot_label=""),
               dict(current="next", target="small", snapshot_label="bad label"), dict(current="next", target="zzz", snapshot_label="x")):
        with pytest.raises(ms.SettingsError):
            ms.plan_switch(**kw)


def test_probe():
    p = ms.build_models_probe("https://API.x.com", TOKEN)
    assert p["method"] == "GET" and p["url"] == "https://api.x.com/v1/models" and p["timeout_s"] == 10
    assert p["headers"]["Authorization"] == f"Bearer {TOKEN}" and p["headers"]["Accept"] == "application/json"
    q = ms.build_models_probe("http://localhost:8080/v1", None)
    assert "Authorization" not in q["headers"] and q["url"] == "http://localhost:8080/v1/models"
    line = ms.describe_probe_for_log(p)
    assert TOKEN not in line and "GET https://api.x.com/v1/models" in line and "Bearer ***" in line
    with pytest.raises(ms.SettingsError):
        ms.build_models_probe("http://example.com/v1", None)
    with pytest.raises(ms.SettingsError):
        ms.build_models_probe("https://a.com", "bad token")


def test_parse_models_response():
    ok = {"data": [{"id": "gpt-x"}, {"id": "qwen"}]}
    r = ms.parse_models_response(ok)
    assert r["ok"] and r["models"] == ["gpt-x", "qwen"] and r["reason"]
    assert ms.parse_models_response(json.dumps(ok), expected_model="qwen")["ok"]
    r = ms.parse_models_response(ok, expected_model="zzz")
    assert not r["ok"] and "zzz" in r["reason"] and CYR.search(r["reason"])
    for bad in ({"data": []}, {"data": "x"}, {"data": [{"name": "a"}]}, {"foo": 1}, "not json", None, []):
        r = ms.parse_models_response(bad)
        assert r["ok"] is False and r["reason"] and CYR.search(r["reason"]), bad


@pytest.mark.parametrize("line,exp", [
    ("/model", {"action": "show"}),
    ("/модель", {"action": "show"}),
    ("/model use next", {"action": "use", "choice": "next"}),
    ("/model use 7b", {"action": "use", "choice": "small"}),
    ("/model use 8B", {"action": "use", "choice": "small"}),
    ("/model use qwen3-8b", {"action": "use", "choice": "small"}),
    ("/model use 80b", {"action": "use", "choice": "next"}),
    ("/model use qwen3-next", {"action": "use", "choice": "next"}),
    ("/model use custom", {"action": "use", "choice": "custom"}),
    ("/модель выбрать small", {"action": "use", "choice": "small"}),
    ("/model builtin", {"action": "use", "choice": "builtin"}),
    ("/model test", {"action": "test"}),
    ("/model custom https://API.x.com", {"action": "custom", "url": "https://api.x.com/v1", "token_file": None, "token_env": None}),
    ("/model custom https://a.com --token-file /etc/aios/secrets/t", {"action": "custom", "url": "https://a.com/v1", "token_file": "/etc/aios/secrets/t", "token_env": None}),
    ("/model custom https://a.com --token-env MY_KEY", {"action": "custom", "url": "https://a.com/v1", "token_file": None, "token_env": "MY_KEY"}),
    ("/model https://a.com/v1", {"action": "custom", "url": "https://a.com/v1", "token_file": None, "token_env": None}),
])
def test_chat_command(line, exp):
    assert ms.parse_chat_command(line) == exp


@pytest.mark.parametrize("line", [
    "", "hello", "/model use", "/model use gpt", "/model zzz", "/model custom", "/model custom notaurl",
    "/model custom https://a.com --token-file /etc/aios/secrets/t --token-env K",
    "/model custom https://a.com --token-file /tmp/t", "/model custom https://a.com --token-env lower",
    "/model custom http://example.com/v1",
])
def test_chat_command_bad(line):
    with pytest.raises(ms.SettingsError):
        ms.parse_chat_command(line)


@pytest.mark.parametrize("line", ["/model custom https://a.com --token sk-secret-value-123", "/model custom https://a.com --token=sk-secret-value-123",
                                  "/model custom https://a.com --api-key sk-secret-value-123"])
def test_chat_command_rejects_inline_token(line):
    with pytest.raises(ms.SettingsError) as e:
        ms.parse_chat_command(line)
    assert "sk-secret-value-123" not in str(e.value) and CYR.search(str(e.value))


def test_validate_form():
    r = ms.validate_form({"choice": "next"})
    assert r == {"ok": True, "errors": {}, "normalized": {"choice": "next", "url": None, "token_set": False}}
    r = ms.validate_form({"choice": "custom", "url": "https://API.x.com", "token": TOKEN, "junk": 1})
    assert r["ok"] and r["normalized"] == {"choice": "custom", "url": "https://api.x.com/v1", "token_set": True}
    assert TOKEN not in json.dumps(r)
    r = ms.validate_form({"choice": "custom", "url": "http://example.com", "token": "bad"})
    assert not r["ok"] and set(r["errors"]) == {"url", "token"} and all(CYR.search(v) for v in r["errors"].values())
    r = ms.validate_form({"choice": "custom", "url": "https://a.com", "token": "", "keep_existing_token": True})
    assert r["ok"] and r["normalized"]["token_set"] is False
    r = ms.validate_form({"choice": "custom", "url": "https://a.com", "token": ""})
    assert not r["ok"] and "token" in r["errors"]
    r = ms.validate_form({"choice": "custom"})
    assert not r["ok"] and "url" in r["errors"]
    r = ms.validate_form({"choice": "zzz"})
    assert not r["ok"] and "choice" in r["errors"]

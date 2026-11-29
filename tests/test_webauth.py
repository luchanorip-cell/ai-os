import pytest

from aios.webauth import (
    COOKIE_NAME,
    TOKEN_PATH,
    AuthError,
    authorize_request,
    first_boot_notice,
    format_token_record,
    generate_token,
    hash_secret,
    parse_authorization,
    parse_token_record,
    rate_limit,
    verify_secret,
)


def test_constants_and_token() -> None:
    assert TOKEN_PATH == "/aios/etc/webchat.token"
    assert COOKIE_NAME == "aios_session"
    entropy = bytes(range(16))
    token = generate_token(entropy=entropy)
    assert token == entropy.hex()
    assert len(token) == 32
    with pytest.raises(AuthError):
        generate_token(nbytes=16, entropy=b"short")
    digest = hash_secret("s3cret", "salt")
    assert verify_secret("s3cret", "salt", digest) is True
    assert verify_secret("other", "salt", digest) is False
    with pytest.raises(AuthError):
        hash_secret("", "salt")


def test_record_notice_and_parse() -> None:
    rec = format_token_record(salt="abc", digest="00ff")
    assert rec == "salt=abc\ndigest=00ff\n"
    assert parse_token_record(rec) == {"salt": "abc", "digest": "00ff"}
    notice = first_boot_notice("deadbeef")
    assert "deadbeef" in notice and "9080" in notice
    assert parse_authorization(header="Bearer tok123", cookie="") == "tok123"
    assert parse_authorization(header="", cookie="aios_session=cook") == "cook"
    assert parse_authorization(header="Bearer from-header", cookie="aios_session=from-cookie") == "from-header"
    assert parse_authorization(header="", cookie="") is None


def test_rate_limit() -> None:
    history = [50.0, 70.0, 90.0]
    ok = rate_limit(key="127.0.0.1", now=100.0, window=60.0, max_attempts=4, history=history)
    assert ok["allowed"] is True and ok["retry_after"] == 0
    assert history == [50.0, 70.0, 90.0]
    blocked = rate_limit(key="x", now=100.0, window=60.0, max_attempts=3, history=history)
    assert blocked["allowed"] is False and blocked["retry_after"] > 0
    with pytest.raises(AuthError):
        rate_limit(key="x", now=1.0, window=0.0, max_attempts=1, history=[])


def test_authorize_request() -> None:
    secret = "tok"
    salt = "s1"
    stored = {"salt": salt, "digest": hash_secret(secret, salt)}
    attempts = {"10.0.0.5": [1.0]}
    page = authorize_request(
        method="GET",
        path="/",
        stored=stored,
        client_ip="10.0.0.5",
        bind_host="0.0.0.0",
        now=100.0,
        attempts=attempts,
    )
    assert page["allowed"] is True and page["status"] == 200
    forbidden = authorize_request(
        method="GET",
        path="/",
        stored=stored,
        client_ip="10.0.0.5",
        bind_host="127.0.0.1",
        now=100.0,
        attempts=attempts,
    )
    assert forbidden["allowed"] is False and forbidden["status"] == 403
    no_tok = authorize_request(
        method="POST",
        path="/chat",
        stored=stored,
        client_ip="10.0.0.5",
        bind_host="0.0.0.0",
        now=100.0,
        attempts=attempts,
    )
    assert no_tok["status"] == 401
    ok = authorize_request(
        method="POST",
        path="/chat",
        header="Bearer tok",
        stored=stored,
        client_ip="10.0.0.5",
        bind_host="0.0.0.0",
        now=100.0,
        attempts=attempts,
    )
    assert ok["allowed"] is True and ok["status"] == 200
    assert attempts == {"10.0.0.5": [1.0]}
    limited = authorize_request(
        method="POST",
        path="/chat",
        stored=stored,
        client_ip="1.2.3.4",
        bind_host="0.0.0.0",
        now=50.0,
        attempts={"1.2.3.4": [i * 1.0 for i in range(10)]},
    )
    assert limited["status"] == 429

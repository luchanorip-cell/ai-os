import json

import pytest

from aios.webchat import WebChatError, handle_request, parse_user_message, render_index_html


def test_index_html() -> None:
    html = render_index_html(title="Тест")
    low = html.lower()
    assert "<!doctype html>" in low
    assert "<title>Тест</title>" in html
    assert 'method="post"' in low
    assert 'action="/chat"' in low
    assert 'name="message"' in low
    assert "charset" in low
    assert "ИИ-ОС" in html or "aios" in low


def test_parse_json_and_form() -> None:
    assert parse_user_message(body='{"message":"привет"}'.encode("utf-8"), content_type="application/json") == "привет"
    assert (
        parse_user_message(
            body=b"message=%D0%BF%D1%80%D0%B8%D0%B2%D0%B5%D1%82",
            content_type="application/x-www-form-urlencoded",
        )
        == "привет"
    )
    with pytest.raises(WebChatError):
        parse_user_message(body=b'{"message":"  "}', content_type="application/json")
    with pytest.raises(WebChatError):
        parse_user_message(body=b"{}", content_type="text/plain")


def test_handle_get_and_post() -> None:
    get = handle_request(method="GET", path="/")
    assert get["status"] == 200
    assert get["headers"]["Content-Type"].startswith("text/html")
    assert b"message" in get["body"]

    post = handle_request(
        method="POST",
        path="/chat",
        body=b'{"message":"hi"}',
        content_type="application/json",
        reply_text="здравствуйте",
    )
    assert post["status"] == 200
    data = json.loads(post["body"].decode("utf-8"))
    assert data == {"reply": "здравствуйте", "user": "hi"}

    down = handle_request(
        method="POST",
        path="/chat",
        body=b'{"message":"hi"}',
        content_type="application/json",
        reply_text=None,
    )
    assert down["status"] == 503
    assert handle_request(method="GET", path="/nope")["status"] == 404
    assert handle_request(method="DELETE", path="/")["status"] == 405

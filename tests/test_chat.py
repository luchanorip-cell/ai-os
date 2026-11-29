import pytest

from aios.chat import (
    DEFAULT_TEMPERATURE,
    DEFAULT_TOP_P,
    ChatError,
    append_turn,
    build_chat_request,
    format_tty,
    new_history,
    parse_assistant_message,
)


def test_defaults_from_best_practices() -> None:
    assert DEFAULT_TEMPERATURE == 0.7
    assert DEFAULT_TOP_P == 0.8


def test_history_and_immutability() -> None:
    h0 = new_history("ты демон ИИ-ОС")
    assert h0 == [{"role": "system", "content": "ты демон ИИ-ОС"}]
    assert new_history(None) == []
    assert new_history("   ") == []
    h1 = append_turn(h0, "user", "привет")
    assert h0 == [{"role": "system", "content": "ты демон ИИ-ОС"}]
    assert h1[-1] == {"role": "user", "content": "привет"}


def test_append_rejects_bad() -> None:
    with pytest.raises(ChatError):
        append_turn([], "tool", "x")
    with pytest.raises(ChatError):
        append_turn([], "user", "   ")


def test_build_request() -> None:
    hist = append_turn(new_history("sys"), "user", "hi")
    body = build_chat_request(hist, model="Qwen3-Next-80B-A3B-Instruct")
    assert body["model"] == "Qwen3-Next-80B-A3B-Instruct"
    assert body["messages"] == hist
    assert body["temperature"] == 0.7
    assert body["top_p"] == 0.8
    assert "max_tokens" not in body
    body2 = build_chat_request(hist, model="m", max_tokens=16384)
    assert body2["max_tokens"] == 16384
    with pytest.raises(ChatError):
        build_chat_request(hist, model="m", max_tokens=0)
    with pytest.raises(ChatError):
        build_chat_request([], model="m")
    with pytest.raises(ChatError):
        build_chat_request(hist, model="  ")


def test_parse_and_tty() -> None:
    text = parse_assistant_message(
        {"choices": [{"message": {"role": "assistant", "content": "ответ"}}]}
    )
    assert text == "ответ"
    with pytest.raises(ChatError):
        parse_assistant_message({"choices": []})
    with pytest.raises(ChatError):
        parse_assistant_message({"choices": [{"message": {"content": "  "}}]})
    assert format_tty("assistant", "ответ") == "[assistant] ответ"

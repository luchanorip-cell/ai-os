from aios import thinking as T


def test_reasoning_content_field():
    th, ans = T.split({"reasoning_content": "думаю про калькулятор", "content": "Открыл калькулятор."})
    assert th == "думаю про калькулятор" and ans == "Открыл калькулятор."


def test_reasoning_field_and_think_tags():
    th, ans = T.split({"reasoning": "r1", "content": "<think>r2</think>Ответ"})
    assert th == "r1\n\nr2" and ans == "Ответ"


def test_think_tags_only_and_unclosed():
    assert T.split({"content": "<think>план</think>\n\nГотово"}) == ("план", "Готово")
    assert T.split({"content": "план без открытия</think>Готово"}) == ("план без открытия", "Готово")
    assert T.split({"content": "<think>оборвалось"}) == ("оборвалось", "")


def test_no_thinking():
    assert T.split({"content": "просто ответ"}) == ("", "просто ответ")
    assert T.split({"content": None, "tool_calls": [1]}) == ("", "")
    assert T.split(None) == ("", "")


def test_join_steps():
    assert T.join(["a", "", "a", "b"]) == "a\n\n—\n\nb"

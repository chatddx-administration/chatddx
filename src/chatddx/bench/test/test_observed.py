from pydantic import JsonValue

from chatddx.bench.observed import digests


def _answer(content: str, arguments: str | None = None) -> dict[str, JsonValue]:
    calls: list[JsonValue] = (
        []
        if arguments is None
        else [{"id": "x", "function": {"name": "f", "arguments": arguments}}]
    )
    return {"choices": [{"message": {"content": content, "tool_calls": calls}}]}


def test_answers_apart_only_in_spacing_case_and_formatting_are_read_alike() -> None:
    pairs = [
        (_answer("Pneumonia,  likely"), _answer("pneumonia, likely\n")),
        (_answer('{"a": 1, "b": [2]}'), _answer('{"b":[2],"a":1}')),
        (_answer("", '{"a": 1, "b": 2}'), _answer("", '{"b": 2,\n "a": 1}')),
    ]
    for one, other in pairs:
        (said, read), (again, reread) = digests(one), digests(other)
        assert said != again and read == reread
    assert digests(_answer("pneumonia"))[1] != digests(_answer("sepsis"))[1]
    assert digests(_answer('{"a": "X"}'))[1] != digests(_answer('{"a": "x"}'))[1]
    assert digests(None) == (None, None)

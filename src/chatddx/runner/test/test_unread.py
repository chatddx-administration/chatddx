import sys
from uuid import uuid4

import pytest
from pydantic import JsonValue

from chatddx.cli import main
from chatddx.curation import Plan
from chatddx.factors.base import Fingerprint
from chatddx.factors.request import CompiledText
from chatddx.ledger import Call, ItemKey, RunItem
from chatddx.runner.send import STOPPED
from chatddx.runner.unread import contract, unread, why
from chatddx.store.store import Connection, Store
from chatddx.test.helpers import NOW, one_attempt, skeleton
from chatddx.test.world import LINES, NATIVE


def item(
    said: dict[str, JsonValue] | None,
    finish: str | None = None,
    error: str | None = None,
) -> RunItem:
    answered: JsonValue = {"index": 0, "message": said, "finish_reason": finish}
    call = Call(
        request=Fingerprint.of(b"request"),
        started_at=NOW,
        finished_at=NOW,
        attempts=one_attempt(NOW),
        response=None if said is None else {"choices": [answered]},
        error=error,
    )
    return RunItem(
        run=uuid4(),
        key=ItemKey(case="sha256:" + "0" * 64, replicate=0),
        vignette=Fingerprint.of(b"vignette"),
        call=call,
    )


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        (item({"content": "{}"}, "stop"), None),
        (
            item({"reasoning": "Hmm"}, "length"),
            ("cut off at the token limit", "reasoning alone"),
        ),
        (item({"content": None}, "length"), ("cut off at the token limit", "nothing")),
        (
            item({"content": "Sepsis"}, "stop"),
            ("ended by itself", "text that isn't the answer asked for"),
        ),
        (item({"refusal": "No"}, "stop"), ("ended by itself", "a refusal")),
        (
            item({"content": ""}, "quoting the case"),
            ("ended without saying why", "nothing"),
        ),
        (
            item({}, "content_filter"),
            ("held back by a content filter", "a response without an answer in it"),
        ),
        (item(None, error="HTTP 500"), ("the call failed", "no response")),
        (item(None, error=STOPPED), ("stopped by a person", "no response")),
    ],
)
def test_why_an_answer_doesn_t_read(
    plan: Plan, answer: RunItem, cause: tuple[str, str] | None
) -> None:
    assert why(skeleton(plan, NATIVE), answer) == cause


def test_a_text_s_contract_tells_whether_the_prompt_shows_its_schema(
    plan: Plan,
) -> None:
    prompted = skeleton(plan, "prompted")
    assert contract(prompted) == "text with its schema shown"
    assert isinstance(prompted.contract, CompiledText)
    hidden = skeleton(plan, LINES).model_copy(update={"contract": prompted.contract})
    assert contract(hidden) == "text with its schema not shown"
    assert contract(skeleton(plan, LINES)) == "text without a schema"
    assert contract(skeleton(plan, NATIVE)) == "native"


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_the_command_tells_why_answers_don_t_read_by_what_was_asked(
    conn: Connection,
    db: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = unread(Store(conn))
    monkeypatch.setenv("DB_NAME", db)
    monkeypatch.setattr(sys, "argv", ["chatddx", "count-unread"])
    main()
    said = capsys.readouterr().out
    answers = sum(t.answers for t in found.values())
    failed = sum(t.why.total() for t in found.values())
    assert f"{answers} answers in scored runs, {failed} don't read" in said
    for asked, tally in found.items():
        assert f"{asked.model}, {asked.contract}, " in said
        assert f"{tally.why.total()} of {tally.answers} don't read" in said

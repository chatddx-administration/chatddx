import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import JsonValue

from chatddx.factors.base import resolve
from chatddx.factors.engine import model_of
from chatddx.factors.request import CompiledText, Skeleton
from chatddx.factors.response import choice, message, reasoning, tool_calls
from chatddx.factors.trial import Trial
from chatddx.ledger import RunItem
from chatddx.store import Store

from .outcome import outcome

type End = Literal[
    "stopped by a person",
    "the call failed",
    "cut off at the token limit",
    "held back by a content filter",
    "ended by itself",
    "ended without saying why",
]
type Held = Literal[
    "no response",
    "a response without an answer in it",
    "reasoning alone",
    "a refusal",
    "a tool call alone",
    "text that isn't the answer asked for",
    "nothing",
]

# Policy: what an engine says is sensitive, how it ended included, so only what is known
# here is said of it.
_ENDS: dict[str, End] = {
    "length": "cut off at the token limit",
    "content_filter": "held back by a content filter",
    "stop": "ended by itself",
    "tool_calls": "ended by itself",
}


@dataclass(frozen=True, order=True)
class Asked:
    """What was asked: the model, the contract its answer goes by, for text also whether
    it is held to a schema that the prompt shows, and the most tokens it may write,
    reasoning included."""

    model: str
    contract: str
    limit: int | None


@dataclass
class Unread:
    """How many answers were asked for alike, and why those that don't read don't."""

    answers: int = 0
    why: Counter[tuple[End, Held]] = field(default_factory=Counter)


def unread(store: Store) -> dict[Asked, Unread]:
    """The answers of each scored, finished run, by what was asked. Reads every such run's
    items, which are sensitive; what it returns holds nothing of them."""
    found: dict[Asked, Unread] = {}
    for started in store.started(store.finished_runs()):
        if not store.scores_of(started.run):
            continue
        trial = resolve(store.get, started.trial, Trial)
        skeleton = resolve(store.get, trial.skeleton, Skeleton)
        name = model_of(trial.engine, store.get).name
        limits = (skeleton.body.get(k) for k in ("max_completion_tokens", "max_tokens"))
        limit = next((n for n in limits if isinstance(n, int)), None)
        asked = Asked(name, contract(skeleton), limit)
        tally = found.setdefault(asked, Unread())
        for item in store.run(started.run).items:
            tally.answers += 1
            if (cause := why(skeleton, item)) is not None:
                tally.why[cause] += 1
    return found


def contract(skeleton: Skeleton) -> str:
    """The contract's kind, and of a text whether the prompt shows the schema it is held
    to."""
    held = skeleton.contract
    if not isinstance(held, CompiledText):
        return held.kind
    if held.json_schema is None:
        return "text without a schema"
    # Dependency: as Output.guidance_text writes a schema.
    schema = json.dumps(held.json_schema, indent=2, ensure_ascii=False)
    told = (
        "".join(s for s in m.content if isinstance(s, str)) for m in skeleton.messages
    )
    shown = any(schema in text for text in told)
    return "text with its schema shown" if shown else "text with its schema not shown"


def why(skeleton: Skeleton, item: RunItem) -> tuple[End, Held] | None:
    """How an answer that doesn't read ended, and what came in its place; None when it
    reads."""
    went, _ = outcome(skeleton, item)
    last = item.calls[-1]
    held = _held(last.response)
    if went == "stopped":
        return "stopped by a person", held
    if went == "errored":
        return "the call failed", held
    if went != "unread":
        return None
    finish = choice(last.response or {}).get("finish_reason")
    if isinstance(finish, str) and finish in _ENDS:
        return _ENDS[finish], held
    return "ended without saying why", held


def _held(response: Mapping[str, JsonValue] | None) -> Held:
    if response is None:
        return "no response"
    said = message(response)
    if not said:
        return "a response without an answer in it"
    if isinstance(text := said.get("content"), str) and text.strip():
        return "text that isn't the answer asked for"
    if said.get("refusal"):
        return "a refusal"
    if tool_calls(response):
        return "a tool call alone"
    return "reasoning alone" if reasoning(said) else "nothing"

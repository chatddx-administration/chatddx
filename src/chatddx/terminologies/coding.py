import json
import random
from collections.abc import Callable, Iterable, Sequence
from typing import cast

from pydantic import JsonValue

from .likeness import Likeness
from .terminology import Terminology

type Ask = Callable[[str, dict[str, JsonValue]], JsonValue | None]
"""Puts a prompt to a model, its answer held to a JSON schema; None when what it says
doesn't read."""

SHORTLIST = 20
_EACH = 12
_NONE = "none"

# Policy: whoever codes a text is given the text alone, not its case, its target or the
# model that wrote it, so that it can't be coded to fit.
_REWRITE = """\
Below is what someone wrote as a diagnosis. Say which diagnosis it names, in the words \
the ICD-11 would use, in English.

- Spell out abbreviations, and leave out what isn't part of the diagnosis, such as how \
sure the writer is, or reasons for it.
- Keep what makes it more specific, such as its cause, site or course, or that it is \
malignant.
- Keep a "not" or a "without" with what it denies: "not VT" isn't ventricular tachycardia.
- Give one name, or one for each where it names several diagnoses, or a cause and what it \
leads to, such as a tumour and the obstruction it causes.
- Give no names where it names no diagnosis.

Answer with a JSON object and nothing else, such as {"names": ["Myocardial infarction"]}.

What they wrote:
"""
_PICK = """\
Below is what someone wrote as a diagnosis, then a numbered list of ICD-11 entities. Say \
which entity the text names.

- Pick the one that means the same. Where none does, pick the closest that is broader: \
never one that says more than the text does.
- Pick several only where the text names several diagnoses, or a cause and what it leads \
to: one for each.
- How sure the writer is doesn't matter, unless they rule it out.
- Pick "none" where no entity on the list means the same or is a broader form of it, or \
where the text names no diagnosis. One that is only alike, or of another site, doesn't.
- Never pick what the text denies.

Answer with a JSON object and nothing else, such as {"picks": ["3"]} or \
{"picks": ["none"]}.

What they wrote:
"""
PROMPTS = (_REWRITE, _PICK)


def rewritten(ask: Ask, text: str) -> tuple[str, ...] | None:
    """What a model says the text names, in a terminology's words: none where it names
    no diagnosis. None when its answer doesn't read."""
    return _strings(ask(_REWRITE + text, _listing("names", {"type": "string"})))


def shortlist(likeness: Likeness, texts: Iterable[str]) -> tuple[str, ...]:
    """The concepts proposed for any of the texts, each text's likest before any's next.
    Searches once a text."""
    proposed = [likeness.proposed(t, _EACH) for t in dict.fromkeys(texts) if t.strip()]
    found = dict.fromkeys(
        ps[rank].concept for rank in range(_EACH) for ps in proposed if rank < len(ps)
    )
    return tuple(found)[:SHORTLIST]


def picked(
    ask: Ask, terminology: Terminology, text: str, among: Sequence[str], order: str
) -> frozenset[str] | None:
    """The concepts a model picks for the text, none where it picks none of them. None
    when its answer doesn't read. `order` decides the order it is shown them in."""
    if not among:
        return frozenset()
    shown = sorted(among)
    random.Random(f"{order}\n{text}").shuffle(shown)
    options = {str(n): concept for n, concept in enumerate(shown, 1)}
    told = "\n".join(
        f"{n}. {_described(terminology, concept)}" for n, concept in options.items()
    )
    choice: dict[str, JsonValue] = {"type": "string", "enum": [*options, _NONE]}
    said = _strings(
        ask(f"{_PICK}{text}\n\nEntities:\n{told}", _listing("picks", choice))
    )
    if not said or not set(said) <= {*options, _NONE}:
        return None
    return frozenset(options[n] for n in said if n != _NONE)


def _listing(name: str, items: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {name: {"type": "array", "items": items}},
        "required": [name],
        "additionalProperties": False,
    }


def _strings(answer: JsonValue | None) -> tuple[str, ...] | None:
    if not isinstance(answer, dict) or len(answer) != 1:
        return None
    (said,) = answer.values()
    if not isinstance(said, list) or not all(isinstance(s, str) for s in said):
        return None
    return tuple(cast(list[str], said))


def _described(terminology: Terminology, concept: str) -> str:
    name = json.dumps(terminology.name(concept), ensure_ascii=False)
    parents = [
        terminology.name(p)
        for p in terminology.concepts[concept]
        if p != terminology.root
    ]
    return f"{name}, a kind of {'; '.join(parents)}" if parents else name

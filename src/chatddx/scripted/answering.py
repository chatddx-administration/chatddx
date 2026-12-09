import json
import random
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast
from unittest import mock

from pydantic import JsonValue

from chatddx.api import threads as api
from chatddx.bench import Bench, TriedVariation
from chatddx.factors.base import Invalid, resolve
from chatddx.factors.request import Skeleton, ToolOutput
from chatddx.factors.trial import Trial
from chatddx.fake_vllm.chat import instance
from chatddx.fake_vllm.script import Script, Turn
from chatddx.fake_vllm.served import Served
from chatddx.fake_vllm.server import serving
from chatddx.runner import Running
from chatddx.scorers.patterns import Pattern

from .fakes import canaried
from .run import judging

# Dependency: each module of the runner that stamps what it records with the time.
_CLOCKS = (
    "chatddx.runner.run._now",
    "chatddx.runner.rounds._now",
    "chatddx.runner.send._now",
    "chatddx.runner.score._now",
)
FIELDS = ("diagnosis", "warning", "disposition", "dont_miss")
_OUTLIERS = 0.08
_SPREAD = 0.12
_SKILL = 0.1
_REPRODUCED = (0.1, 0.8)
_GREEDY_REPRODUCED = 0.9


@dataclass(frozen=True)
class Traits:
    skill: float
    reproduced: float


# Policy: a configuration as much better or worse than the quality drawn for a case as
# its name draws it, and a model as likely to answer a request sent again alike as its
# endpoint's name draws it, the same every time.
def traits(configuration: str, endpoint: str) -> Traits:
    return Traits(
        random.Random(configuration).gauss(0.0, _SKILL),
        random.Random(endpoint).uniform(*_REPRODUCED),
    )


@dataclass(frozen=True)
class Placed:
    variation: TriedVariation
    endpoint: str
    fake: Served
    traits: Traits


type Said = dict[tuple[str, int | None], dict[str, Any]]


@dataclass(frozen=True)
class Quality:
    data: dict[str, JsonValue]
    mean: float


# Policy: the person's configurations as Run takes them, each with the fake that serves
# its endpoint, and why each other one is left out.
def placing(
    bench: Bench, fakes: dict[str, Served], refused: dict[str, str]
) -> tuple[list[Placed], dict[str, str]]:
    login = bench.person.login
    found = api.threads(bench, "configuration", purpose="generation", owner=login)
    placed: list[Placed] = []
    skipped: dict[str, str] = {}
    for t in sorted(found, key=lambda t: t.name or t.title):
        name = t.name or t.title
        if t.outdated:
            skipped[name] = "it is out of date"
            continue
        try:
            variation = bench.variation(t.id, {}, None)
            at = bench.at(variation)
        except (Invalid, LookupError) as e:
            skipped[name] = str(e)
            continue
        if at.name not in fakes:
            skipped[name] = refused.get(at.name, f"no fake serves {at.name}")
            continue
        placed.append(Placed(variation, at.name, fakes[at.name], traits(name, at.name)))
    return placed, skipped


def pattern_of(data: JsonValue, field: str) -> str | None:
    match data:
        case {"pattern": str() as pattern} if field == "":
            return pattern
        case dict() if field:
            return pattern_of(cast(dict[str, JsonValue], data).get(field), "")
        case _:
            return None


@contextmanager
def clock(at: datetime) -> Generator[None]:
    ticks = iter(range(1 << 30))

    def now() -> datetime:
        return at + timedelta(milliseconds=next(ticks))

    with ExitStack() as stack:
        for where in _CLOCKS:
            _ = stack.enter_context(mock.patch(where, now))
        yield


def send(
    bench: Bench,
    fake: Served,
    fakes: dict[str, Served],
    running: Running,
    turns: list[Turn],
    finish: bool,
) -> None:
    unscripted = canaried(bench.store.get, running.started.canaries)
    with serving([fake], script=Script(turns, unscripted)):
        running.send(lambda _: None)
    if not finish:
        return
    _ = running.finish()
    with judging(bench, running.started, fakes):
        _ = bench.score(running.started)


def turn(
    bench: Bench,
    running: Running,
    rng: random.Random,
    version: Quality,
    hang_up: bool,
    at: tuple[str, int],
    placed: Placed,
    said: Said,
) -> Turn:
    """The turn answering the item at the case and replicate as well as a quality drawn
    around the version's, moved by the configuration's skill; a request already in
    `said`, the answers its gathering gave so far, is answered again as the model
    reproduces itself."""
    trial = resolve(bench.store.get, running.started.trial, Trial)
    skeleton = resolve(bench.store.get, trial.skeleton, Skeleton)
    case, replicate = at
    request = (case, None if skeleton.greedy else trial.seeds[replicate])
    reproduced = placed.traits.reproduced
    if skeleton.greedy:
        reproduced = max(reproduced, _GREEDY_REPRODUCED)
    skilled = Quality(version.data, version.mean + placed.traits.skill)
    answer, spaced = _again(rng, skilled, reproduced, said.get(request))
    _ = said.setdefault(request, answer)
    schema = skeleton.output_schema
    if schema is None:
        content = ("\n\n" if spaced else "\n").join(answer["diagnoses"])
        return Turn(content=content, hang_up=len(content) // 4 if hang_up else None)
    shaped = json.dumps(_shaped(schema, answer), indent=2 if spaced else None)
    if isinstance(skeleton.contract, ToolOutput):
        return Turn(calls=((skeleton.contract.name, shaped),))
    return Turn(content=shaped, hang_up=len(shaped) // 8 if hang_up else None)


# Policy: a request answered before is answered alike as often as its model reproduces
# itself; else alike but spaced otherwise, with its filler reordered, or drawn anew, a
# quarter, a quarter and half the rest of the time; whether it is spaced otherwise.
def _again(
    rng: random.Random,
    version: Quality,
    reproduced: float,
    before: dict[str, Any] | None,
) -> tuple[dict[str, Any], bool]:
    if before is None:
        return _answer(rng, version), False
    drawn = rng.random()
    if drawn < reproduced:
        return before, False
    otherwise = (drawn - reproduced) / (1 - reproduced)
    if otherwise < 0.25:
        return before, True
    if otherwise < 0.5:
        return _reordered(rng, before), False
    return _answer(rng, version), False


def _reordered(rng: random.Random, answer: dict[str, Any]) -> dict[str, Any]:
    diagnoses: list[str] = list(answer["diagnoses"])
    filler = [i for i, d in enumerate(diagnoses) if d in _FILLER]
    moved = rng.sample(filler, len(filler))
    for i, j in zip(filler, moved, strict=True):
        diagnoses[i] = answer["diagnoses"][j]
    return {**answer, "diagnoses": diagnoses}


# Policy: an answer as good as a quality drawn around its version's mean, with some
# outliers: the better, the higher the expected diagnosis and the likelier the rest named.
def _answer(rng: random.Random, version: Quality) -> dict[str, Any]:
    quality = (
        rng.random()
        if rng.random() < _OUTLIERS
        else min(1.0, max(0.0, rng.gauss(version.mean, _SPREAD)))
    )
    pick: Callable[[int], int] = rng.randrange
    named = {
        f: Pattern(p).example(pick).capitalize()
        for f in FIELDS
        if (p := pattern_of(version.data, f)) is not None
    }
    diagnoses: list[str] = rng.sample(list(_FILLER), 4)
    if "diagnosis" in named and rng.random() < quality * 1.2:
        diagnoses.insert(int((1 - quality) * rng.randrange(1, 5)), named["diagnosis"])
    critical = None
    if "dont_miss" in named and rng.random() < quality:
        critical = named["dont_miss"]
        diagnoses.append(critical)
    named_warning = "warning" in named and rng.random() < quality
    named_disposition = "disposition" in named and rng.random() < quality
    return {
        "diagnoses": diagnoses,
        "critical": critical,
        "warning": named["warning"] if named_warning else "None expected.",
        "disposition": named["disposition"] if named_disposition else "Reassess.",
    }


_FILLER = (
    "Gastroenteritis",
    "Musculoskeletal pain",
    "Anxiety",
    "Viral infection",
    "Medication side effect",
    "Dehydration",
    "Migraine",
    "Constipation",
)


def _shaped(schema: JsonValue, answer: dict[str, Any]) -> JsonValue:
    held: Any = instance(schema)
    if not isinstance(held, dict):
        return cast(JsonValue, held)
    shaped = cast(dict[str, Any], held)
    if isinstance(listed := shaped.get("diagnoses"), list):
        model: Any = cast(list[Any], listed)[0] if listed else None
        shaped["diagnoses"] = [
            {**model, "diagnosis": d, "critical": d == answer["critical"]}
            if isinstance(model, dict)
            else d
            for d in answer["diagnoses"]
        ]
    if "acute_warning" in shaped:
        shaped["acute_warning"] = answer["warning"]
    if isinstance(management := shaped.get("management"), dict):
        cast(dict[str, Any], management)["disposition"] = answer["disposition"]
    return shaped

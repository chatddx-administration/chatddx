import json
import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import JsonValue

from chatddx import settings
from chatddx.bench import Bench, NotFound
from chatddx.bench.breakdown import Similarity, similarity
from chatddx.bench.observed import digests
from chatddx.factors.base import resolve
from chatddx.factors.request import Skeleton
from chatddx.factors.scoring import Scorer, Scoring
from chatddx.factors.trial import Trial
from chatddx.ledger.run import RunStarted
from chatddx.scorers.answer import Answer, read
from chatddx.scorers.shipped import unit_of

from .pages import BenchDep, page
from .titles import display_case

router = APIRouter()


class Picked(NamedTuple):
    scorer: str
    view: int
    label: str


class Scored(NamedTuple):
    href: str
    value: float | None
    elsewhere: bool


class Piece(NamedTuple):
    text: str
    change: str | None


class Sent(NamedTuple):
    run: UUID
    at: datetime
    replicate: int
    answer: Answer
    said: tuple[str | None, str | None] | None
    scored: Scored | None
    similarity: Similarity | None
    diff: list[Piece] | None


@router.get("/requests/{run}/{case}/{replicate}")
def requested(
    request: Request,
    bench: BenchDep,
    run: UUID,
    case: str,
    replicate: int,
    scorer: str | None = None,
    view: int | None = None,
) -> Response:
    started = bench.run(run)
    trial = resolve(bench.store.get, started.trial, Trial)
    if case not in trial.cases or not 0 <= replicate < len(trial.seeds):
        raise NotFound(
            f"run {run} sent no request for case {case}, replicate {replicate}"
        )
    skeleton = resolve(bench.store.get, trial.skeleton, Skeleton)
    views = _views(bench, run)
    picked = next(
        (v for v in views if (v.scorer, v.view) == (scorer, view)),
        views[0] if views else None,
    )
    scoring = None if picked is None else _scoring(bench, run, picked.scorer)
    mine = _sent(bench, started, skeleton, case, replicate, picked, scoring)
    found = repeats(bench, started, trial, skeleton, case, replicate)
    latest = found[-settings.ROWS_PER_PAGE :]
    others = [
        _against(mine, _sent(bench, r, skeleton, case, at, picked, scoring))
        for r, at in latest
    ]
    handle, _ = bench.under(trial.engine)
    return page(
        request,
        "request.html",
        person=bench.person,
        run=run,
        case=case,
        replicate=replicate,
        title=display_case(bench.titled_case(case)),
        skeleton=bench.title(trial.skeleton),
        engine=handle.name if handle is not None else bench.title(trial.engine),
        seed=None if skeleton.greedy else trial.seeds[replicate],
        views=views,
        picked=picked,
        unit=""
        if picked is None
        else unit_of(resolve(bench.store.get, picked.scorer, Scorer), picked.view),
        mine=mine,
        others=others,
        unshown=len(found) - len(latest),
    )


def repeats(
    bench: Bench,
    run: RunStarted,
    trial: Trial,
    skeleton: Skeleton,
    case: str,
    replicate: int,
) -> list[tuple[RunStarted, int]]:
    """The items of the person's other runs that send the same request as the run's
    at the case and replicate, oldest first. Reads each of the person's runs reaching
    the case and resolves its trial."""
    alike = trial.single(skeleton, case, replicate).digest
    found: list[tuple[RunStarted, int]] = []
    for other in sorted(bench.runs(reaching=case), key=lambda r: r.at):
        held = resolve(bench.store.get, other.trial, Trial)
        if held.skeleton != trial.skeleton or case not in held.cases:
            continue
        for at in range(len(held.seeds)):
            if (other.run, at) == (run.run, replicate):
                continue
            if held.single(skeleton, case, at).digest == alike:
                found.append((other, at))
    return found


def _views(bench: Bench, run: UUID) -> list[Picked]:
    found: list[Picked] = []
    for digest in dict.fromkeys(_scored_by(bench, run).values()):
        scorer = resolve(bench.store.get, digest, Scorer)
        labels = bench.labels(digest)
        title = bench.title(digest)
        found.extend(
            Picked(digest, i, f"{title} › {labels.get(i, str(i))}")
            for i in range(len(scorer.views))
        )
    return found


def _scored_by(bench: Bench, run: UUID) -> dict[UUID, str]:
    return {
        s.score: resolve(bench.store.get, s.scoring, Scoring).scorer
        for s in sorted(bench.store.scores_of(run), key=lambda s: s.at, reverse=True)
    }


def _scoring(bench: Bench, run: UUID, scorer: str) -> str | None:
    for s in sorted(bench.store.scores_of(run), key=lambda s: s.at, reverse=True):
        if resolve(bench.store.get, s.scoring, Scoring).scorer == scorer:
            return s.scoring
    return None


def _sent(
    bench: Bench,
    run: RunStarted,
    skeleton: Skeleton,
    case: str,
    replicate: int,
    picked: Picked | None,
    scoring: str | None,
) -> Sent:
    item = next(
        i
        for i in bench.store.run(run.run).items
        if i.key.case == case and i.key.replicate == replicate
    )
    response = item.calls[-1].response
    said = digests(response)
    return Sent(
        run=run.run,
        at=run.at,
        replicate=replicate,
        answer=read(skeleton, response),
        said=None if said[0] is None else said,
        scored=None
        if picked is None
        else _value(bench, run.run, case, replicate, picked, scoring),
        similarity=None,
        diff=None,
    )


# Policy: a value is read from the latest score under the scorer picked, of the scoring
# this request's own score is of where there is one, so that a value apart from this one
# is the run's rather than another expectation's unless it says so.
def _value(
    bench: Bench,
    run: UUID,
    case: str,
    replicate: int,
    picked: Picked,
    scoring: str | None,
) -> Scored | None:
    found: list[tuple[bool, UUID, float | None]] = []
    for s in sorted(bench.store.scores_of(run), key=lambda s: s.at, reverse=True):
        if resolve(bench.store.get, s.scoring, Scoring).scorer != picked.scorer:
            continue
        for item in bench.store.score(s.score).items:
            key = (item.key.case, item.key.replicate, item.view)
            if key == (case, replicate, picked.view):
                found.append((s.scoring != scoring, s.score, item.value))
    if not found:
        return None
    elsewhere, score, value = min(found, key=lambda f: f[0])
    href = f"/scores/{score}/{case}/{replicate}/{picked.view}"
    return Scored(href, value, elsewhere)


def _against(mine: Sent, other: Sent) -> Sent:
    found = similarity(
        mine.said,
        other.said,
        None if mine.scored is None else mine.scored.value,
        None if other.scored is None else other.scored.value,
    )
    diff = (
        None
        if found in (None, "identical")
        else _diff(_text(mine.answer.value), _text(other.answer.value))
    )
    return other._replace(similarity=found, diff=diff)


def _text(value: JsonValue | None) -> str:
    if value is None or isinstance(value, str):
        return value or ""
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False)


_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")


def _diff(mine: str, theirs: str) -> list[Piece]:
    a, b = _TOKEN.findall(mine), _TOKEN.findall(theirs)
    found: list[Piece] = []
    for op, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            found.append(Piece("".join(a[i:j]), None))
            continue
        if j > i:
            found.append(Piece("".join(a[i:j]), "removed"))
        if m > k:
            found.append(Piece("".join(b[k:m]), "added"))
    return found

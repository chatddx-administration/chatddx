from typing import Annotated, NamedTuple
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import JsonValue

from chatddx.bench import NotFound
from chatddx.factors.base import resolve
from chatddx.factors.request import Skeleton
from chatddx.factors.scoring import Expectation, Scorer, Scoring
from chatddx.factors.trial import Trial
from chatddx.ledger.score import ScoreItem, Spoken
from chatddx.scorers.answer import read
from chatddx.scorers.scorer import Mark, Replayed, Verdicts, explain_view
from chatddx.scorers.shipped import function, unit_of

from .judged import judged, verdicts_of
from .pages import BenchDep, page
from .requests import repeats
from .titles import display_case

router = APIRouter()


class Segment(NamedTuple):
    text: str
    marked: bool


@router.get("/scores/{score}/{case}/{replicate}/{view}")
def scored(
    request: Request,
    bench: BenchDep,
    score: UUID,
    case: str,
    replicate: int,
    view: int,
    voice: Annotated[int, Query(ge=0)] = 0,
) -> Response:
    try:
        held = bench.store.score(score)
    except LookupError:
        raise NotFound(f"no score {score} of yours") from None
    run = bench.run(held.started.run)
    scoring = resolve(bench.store.get, held.started.scoring, Scoring)
    scorer = resolve(bench.store.get, scoring.scorer, Scorer)
    item = next(
        (
            i
            for i in held.items
            if i.key.case == case and i.key.replicate == replicate and i.view == view
        ),
        None,
    )
    if item is None or view >= len(scorer.views):
        raise NotFound(
            f"score {score} has no item for case {case}, replicate {replicate}, "
            + f"view {view}"
        )
    trial = resolve(bench.store.get, run.trial, Trial)
    skeleton = resolve(bench.store.get, trial.skeleton, Skeleton)
    ran = next(
        i
        for i in bench.store.run(run.run).items
        if i.key.case == case and i.key.replicate == replicate
    )
    answer = read(skeleton, ran.calls[-1].response)
    voices = item.spoken
    if voice >= len(voices):
        raise NotFound(f"score {score} has no voice {voice} for view {view}")
    spoken = voices[voice]
    calls = item.calls_for(spoken.expectation)
    against = spoken.expectation or _speaking(bench, scoring, case, view)
    data = (
        None if against is None else resolve(bench.store.get, against, Expectation).data
    )
    shown = scorer.views[view]
    verdicts = None if shown.judge is None else verdicts_of(bench, shown.judge, calls)
    replayed, unreplayed = _replayed(
        scorer, view, answer.value, data, held.started.scorer_version, verdicts
    )
    judging = (
        None
        if shown.judge is None
        else judged(
            bench,
            scoring,
            shown,
            shown.judge,
            calls,
            answer.value,
            data,
            () if replayed is None else replayed.explained.picks,
        )
    )
    labels = bench.labels(scoring.scorer)
    repeated = repeats(bench, run, trial, skeleton, case, replicate)
    return page(
        request,
        "score.html",
        person=bench.person,
        score=held.started,
        run=run.run,
        case=case,
        title=display_case(bench.titled_case(case)),
        scorer=bench.title(scoring.scorer),
        view=shown,
        judging=judging,
        at=view,
        label=labels[view] if view < len(labels) else str(view),
        unit=unit_of(scorer, view),
        item=item,
        spoken=spoken,
        voice=voice,
        voices=[] if len(voices) == 1 else [(_wrote(bench, v), v) for v in voices],
        answer=answer,
        data=data,
        replayed=replayed,
        unreplayed=unreplayed,
        agrees=replayed is not None
        and replayed.explained.scored == (spoken.value, spoken.detail),
        segments=None if replayed is None else _segmented(replayed),
        siblings=_siblings(held.items, case, view),
        replicate=replicate,
        seed=None if skeleton.greedy else trial.seeds[replicate],
        repeats=len(repeated),
        requested=f"/requests/{run.run}/{case}/{replicate}?"
        + urlencode({"scorer": scoring.scorer, "view": view}),
    )


def _speaking(bench: BenchDep, scoring: Scoring, case: str, view: int) -> str | None:
    heard = scoring.heard(bench.store.get).get(case, [])
    return next((v.expectation for v in heard if view in v.views), None)


def _wrote(bench: BenchDep, spoken: Spoken) -> str:
    assert spoken.expectation is not None
    [first, *_] = bench.rows.edits_holding([spoken.expectation])
    return bench.login(first.by)


def _replayed(
    scorer: Scorer,
    view: int,
    answer: JsonValue | None,
    data: JsonValue | None,
    version: int,
    verdicts: Verdicts | None,
) -> tuple[Replayed | None, str | None]:
    if verdicts == []:
        return None, "unasked"
    if data is None:
        return None, "unexpected"
    try:
        metrics = function(scorer)
    except LookupError as e:
        return None, str(e)
    if metrics.version != version:
        return None, f"scored by version {version}, the code is at {metrics.version}"
    return explain_view(scorer, metrics, view, answer, data, verdicts), None


def _segmented(replayed: Replayed) -> list[list[Segment]] | None:
    texts = replayed.explained.texts
    if texts is None:
        return None
    return [
        _segments(text, [m for m in replayed.explained.marks if m.item == i])
        for i, text in enumerate(texts)
    ]


def _segments(text: str, marks: list[Mark]) -> list[Segment]:
    found: list[Segment] = []
    at = 0
    for mark in sorted(marks, key=lambda m: m.start):
        start = max(mark.start, at)
        if start > at:
            found.append(Segment(text[at:start], False))
        if mark.end > start:
            found.append(Segment(text[start : mark.end], True))
        at = max(at, mark.end)
    if at < len(text):
        found.append(Segment(text[at:], False))
    return found


def _siblings(items: tuple[ScoreItem, ...], case: str, view: int) -> list[int]:
    return sorted(
        i.key.replicate for i in items if i.key.case == case and i.view == view
    )

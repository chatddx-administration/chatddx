from collections.abc import Mapping
from contextlib import suppress
from uuid import UUID

from fastapi import APIRouter, Depends

from chatddx.bench import Bench, NotFound
from chatddx.bench.breakdown import Estimate, Gathered, Point, Scored, View
from chatddx.factors.base import resolve
from chatddx.factors.scoring import Scorer
from chatddx.factors.select import field as field_of
from chatddx.store import UnderWay

from . import schemas
from .people import BenchDep
from .standing import baseline_cases
from .state import no_store, refused
from .threads import edits, ours, thread as threads_detail, threads

router = APIRouter(tags=["threads"])


@router.get("/threads/{thread}/breakdown", dependencies=[Depends(no_store)])
def breakdown(bench: BenchDep, thread: int) -> schemas.Broken:
    """How the configuration fared on the World's baseline cases: each baseline
    gathering in the order they ran, each view's estimate over its cases, each case's
    value and its difference from the gathering before, case by case; its means, how
    far its repeats were from it, the baseline cases it left unanswered, and its
    failed items, time and tokens; and the person's other configurations' latest
    baselines on the views they share. Costs a read of each of the person's runs and
    their scores, rows read before held."""
    tag = bench.inventory.baseline
    cases = baseline_cases(bench)
    if tag is None or not cases:
        raise NotFound("this World names no baseline cases")
    numbered = {e.id: e.version for e in edits(bench, thread)}
    owned = _owned(bench)
    held = bench.breakdown(thread, cases, list(owned))
    views = list(held.views)

    def point(p: Point) -> schemas.BrokenPoint:
        return _point(p, numbered, views)

    shown = owned.get(thread) or threads_detail(bench, thread)
    return schemas.Broken(
        name=shown.name or shown.title,
        tag=tag,
        cases=len(cases),
        views=_views(bench, views),
        gatherings=[_gathered(g, numbered, views) for g in held.timeline],
        peers=[
            schemas.BrokenPeer(
                id=p.configuration,
                name=owned[p.configuration].name or owned[p.configuration].title,
                means=[p.point.means.get(v) if v in p.shared else None for v in views],
                point=point(p.point),
            )
            for p in held.peers
        ],
    )


@router.post(
    "/threads/{thread}/breakdown/scores",
    status_code=202,
    responses={202: {"description": "The runs queued to be scored again"}},
)
def scoring_again(bench: BenchDep, thread: int) -> list[UUID]:
    """Scores again each run of the configuration's breakdown that isn't scored as
    things are now, its baseline gatherings' and its peers', by the scorers it is left
    to be scored by, a run already queued or under way left as it is. Costs what the
    breakdown costs and a queueing of each run."""
    cases = baseline_cases(bench)
    if bench.inventory.baseline is None or not cases:
        raise NotFound("this World names no baseline cases")
    held = bench.breakdown(thread, cases, list(_owned(bench)))
    queued: list[UUID] = []
    for run, scorers in held.left.items():
        with refused(), suppress(UnderWay):
            _ = bench.queue_scoring(bench.run(run), scorers)
            queued.append(run)
    return queued


def _owned(bench: Bench) -> dict[int, schemas.Thread]:
    found = threads(bench, "configuration", purpose="generation")
    return {t.id: t for t in ours(bench, found)}


@router.get("/gatherings/{started}", tags=["runs"], dependencies=[Depends(no_store)])
def gathering(
    bench: BenchDep, started: UUID, configuration: int | None = None
) -> schemas.Gathering:
    """The gathering begun by the run `started` under the configuration, else under
    the one `started` ran, a baseline, a review or its runs as they are: itself, the configuration's gathering before it in its shape, its runs,
    each an original or a repeat, and each case it sent or holds, those it holds
    first: the language it went in, whether it was answered, and by view how alike its
    repeat answered, each replicate's value and score, its repeat's, and the gathering
    before's mean, on the views both the version it ran and the configuration's head
    offer that any of its gatherings has a value on. Costs what the configuration's
    breakdown costs."""
    held = bench.begun(started, baseline_cases(bench), configuration)
    if held is None:
        raise NotFound(f"no gathering of yours begun by run {started}")
    thread = held.configuration
    numbered = {e.id: e.version for e in edits(bench, thread)}
    shown = threads_detail(bench, thread)
    views = list(held.views)

    def value(s: Scored) -> schemas.GatheredValue:
        return schemas.GatheredValue(
            value=s.value,
            score=s.score,
            run=s.run,
            replicate=s.replicate,
            seed=s.seed,
        )

    return schemas.Gathering(
        configuration=thread,
        name=shown.name or shown.title,
        shape=held.shape,
        tag=bench.inventory.baseline if held.shape == "baseline" else None,
        cases=len(held.within),
        views=_views(bench, views),
        gathering=_gathered(held.gathered, numbered, views),
        before=None if held.before is None else _gathered(held.before, numbered, views),
        runs=[
            schemas.GatheredRun(run=r.run, language=r.language, repeat=r.repeat)
            for r in held.runs
        ],
        rows=[
            schemas.GatheredCase(
                case=c.case,
                language=c.language,
                answered=c.answered,
                similarity=[c.similarity.get(v) for v in views],
                value=[c.value.get(v) for v in views],
                replicates=[[value(s) for s in c.replicates.get(v, ())] for v in views],
                repeat=[
                    None if (s := c.repeat.get(v)) is None else value(s) for v in views
                ],
                before=[c.before.get(v) for v in views],
            )
            for c in held.cases
        ],
    )


def _point(
    p: Point, numbered: Mapping[int, int], views: list[View]
) -> schemas.BrokenPoint:
    return schemas.BrokenPoint(
        started=p.started,
        at=p.at,
        version=numbered.get(p.version, 0),
        means=[p.means.get(v) for v in views],
        spread=[p.spread.get(v) for v in views],
        alike=p.alike[0],
        compared=p.alike[1],
        languages=[
            schemas.BrokenLanguage(language=k, cases=n)
            for k, n in sorted(p.languages.items(), key=lambda kv: kv[0] or "")
        ],
        failed=p.failed,
        seconds=p.seconds,
        tokens=p.tokens,
        stale=p.stale,
        missing=p.missing,
    )


def _gathered(
    g: Gathered, numbered: Mapping[int, int], views: list[View]
) -> schemas.BrokenGathering:
    return schemas.BrokenGathering(
        digest=g.digest,
        point=_point(g.point, numbered, views),
        estimates=[_estimated(g.estimates.get(view)) for view in views],
        values=[sorted(g.values.get(view, {}).values()) for view in views],
        paired=[_estimated(g.paired.get(view)) for view in views],
    )


def _views(bench: Bench, views: list[View]) -> list[schemas.BrokenView]:
    titles = {t.head.digest: t.name or t.title for t in threads(bench, "scorer")}
    found: list[schemas.BrokenView] = []
    for digest, i in views:
        scorer = resolve(bench.store.get, digest, Scorer)
        label = bench.labels(digest).get(i, str(i))
        found.append(
            schemas.BrokenView(
                scorer=digest,
                view=i,
                label=f"{titles.get(digest, bench.title(digest))} › {label}",
                field=field_of(scorer.views[i].expectation),
            )
        )
    return found


def _estimated(e: Estimate | None) -> schemas.Estimated | None:
    return None if e is None else schemas.Estimated(mean=e.mean, half=e.half, n=e.n)

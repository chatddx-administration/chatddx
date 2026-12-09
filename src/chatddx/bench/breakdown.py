import math
from collections import Counter
from collections.abc import Callable, Collection, Sequence, Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime
from statistics import mean, stdev
from typing import Literal
from uuid import UUID

from chatddx.factors.base import resolve
from chatddx.factors.gatherer import gather
from chatddx.factors.gathering import BASELINE, REVIEW, Center, Seeding
from chatddx.factors.request import Skeleton

from .observed import Observed, Ran, Sent, observed
from .seen import Seen

type View = tuple[str, int]
type Similarity = Literal["identical", "equal", "similar", "different"]
type Shape = Literal["baseline", "review"]

_SHAPES: dict[Shape, tuple[Seeding, ...]] = {"baseline": BASELINE, "review": REVIEW}


@dataclass(frozen=True)
class Estimate:
    """A mean of `n` values, each a case's, with the half-width of its 95% interval,
    None for fewer than two."""

    mean: float
    half: float | None
    n: int


@dataclass(frozen=True)
class Point:
    """One baseline gathering of a configuration: `means` over its replicates, those
    that send the same request averaged first, `spread` and `alike` its repeats
    against those, `missing` the baseline cases none
    of its replicates answered without failing."""

    started: UUID
    at: datetime
    version: int
    means: dict[View, float]
    spread: dict[View, float]
    alike: tuple[int, int]
    languages: dict[str | None, int]
    failed: float
    seconds: float
    tokens: float | None
    stale: bool
    missing: int


@dataclass(frozen=True)
class Gathered:
    """One baseline gathering of the configuration, `digest` the skeleton it ran:
    each view's estimate over its cases, each case's value, and its mean difference
    from the gathering before it on the cases both sent, case by case."""

    digest: str
    point: Point
    estimates: dict[View, Estimate]
    values: dict[View, dict[str, float]]
    paired: dict[View, Estimate]


@dataclass(frozen=True)
class Peer:
    """Another configuration's latest baseline gathering, on the views it shares with
    the one broken down."""

    configuration: int
    point: Point
    shared: tuple[View, ...]


@dataclass(frozen=True)
class Breakdown:
    """How a configuration fared on the baseline cases: the views its skeleton offers,
    its baseline gatherings in the order they ran, a version once for each time it
    ran, its peers among the configurations given, and the runs of them all that
    aren't scored as things are now, with the scorers each is left to be scored by."""

    views: tuple[View, ...]
    timeline: tuple[Gathered, ...]
    peers: tuple[Peer, ...]
    left: dict[UUID, frozenset[str]]


@dataclass(frozen=True)
class _Start:
    ran: tuple[Ran, ...]
    replicates: tuple[Observed, ...]
    repeats: dict[UUID, Observed]
    point: Point
    left: dict[UUID, frozenset[str]]


def breakdown(
    seen: Seen, thread: int, cases: Collection[str], peers: Collection[int] = ()
) -> Breakdown:
    """How the configuration fared on the cases, as the baseline gatherings of its
    versions and of the peers' latest have it. A baseline is a start of runs of none
    but the cases on one seed each, as Run starts one, of no parts replaced. Costs what
    `observed` costs for each of the person's runs, cached rows costing nothing, and
    each configuration's head resolved."""
    within = set(cases)
    offered = _offered(seen)
    views = offered(_head(seen, thread))
    starts = _starts(seen, observed(seen, seen.runs()), within, "baseline")
    mine = [s for s in starts if s.ran[0].configuration == thread]
    timeline = _timeline(views, mine)
    left = {r: by for s in mine for r, by in s.left.items()}
    found: list[Peer] = []
    for other in peers:
        if other == thread:
            continue
        theirs = [s for s in starts if s.ran[0].configuration == other]
        shared = tuple(v for v in offered(_head(seen, other)) if v in views)
        if theirs and shared:
            latest = max(theirs, key=lambda s: s.ran[0].at)
            found.append(Peer(other, latest.point, shared))
            left |= latest.left
    return Breakdown(views, timeline, tuple(found), left)


def _timeline(views: Sequence[View], starts: Sequence[_Start]) -> tuple[Gathered, ...]:
    timeline: list[Gathered] = []
    for s in sorted(starts, key=lambda s: s.point.at):
        digest = s.ran[0].digest
        assert digest is not None
        values = {
            v: {case: mean(xs) for case, xs in by.items()}
            for v, by in _by_case([s]).items()
            if v in views
        }
        before = timeline[-1] if timeline else None
        timeline.append(
            Gathered(
                digest=digest,
                point=s.point,
                estimates={
                    v: e
                    for v in views
                    if (e := estimate(list(values.get(v, {}).values())))
                },
                values=values,
                paired={} if before is None else _paired(views, before.values, values),
            )
        )
    return tuple(timeline)


@dataclass(frozen=True)
class Scored:
    """A case's value under a view in one replicate of a run, with the score it is
    read from and the seed it was sent with, None where greedy."""

    value: float
    score: UUID
    run: UUID
    replicate: int
    seed: int | None


@dataclass(frozen=True)
class GatheredCase:
    """A case in one gathering: the language it went in, whether a replicate of it
    answered without failing, and by view how alike its repeat answered to the
    replicate it repeats, none where either said nothing, its value, its replicates'
    mean with those that send the same request averaged first, each replicate's value,
    its repeat's and the gathering before's value."""

    case: str
    language: str | None
    answered: bool
    similarity: dict[View, Similarity]
    value: dict[View, float]
    replicates: dict[View, tuple[Scored, ...]]
    repeat: dict[View, Scored]
    before: dict[View, float]


@dataclass(frozen=True)
class GatheredRun:
    run: UUID
    language: str | None
    repeat: bool


@dataclass(frozen=True)
class Begun:
    """One gathering of a configuration as a page shows it, `shape` the one it was
    made in, if any, and `within` the cases it is held against: itself, the one before
    it in its shape on cases within those, its runs, and each case it sent or holds,
    those it holds first, on the views both the version it ran and the
    configuration's head offer that any of its gatherings has a value on."""

    configuration: int
    shape: Shape | None
    within: frozenset[str]
    views: tuple[View, ...]
    gathered: Gathered
    before: Gathered | None
    runs: tuple[GatheredRun, ...]
    cases: tuple[GatheredCase, ...]


def begun(
    seen: Seen,
    started: UUID,
    baseline: Collection[str],
    configuration: int | None = None,
) -> Begun | None:
    """The person's gathering begun by `started` under the configuration, else under
    the one `started` ran: a baseline where its runs make one on the `baseline` cases,
    else a review where they make one, else its runs as they are, each an original;
    with the configuration's gathering before it in its shape, None if `started` began
    none under it. Costs what `breakdown` costs."""
    found = observed(seen, seen.runs())
    together = [o for o in found if o.ran.started_with == started]
    thread = configuration
    if thread is None:
        thread = next(
            (o.ran.configuration for o in together if o.ran.run == started), None
        )
    own = [o for o in together if o.ran.configuration == thread]
    if not own or thread is None:
        return None
    sent = frozenset(c for o in own for c in o.ran.cases)
    shape: Shape | None = None
    within = sent
    held = _held(own, sent, None, seen)
    shaped: tuple[tuple[Shape, frozenset[str]], ...] = (
        ("baseline", frozenset(baseline)),
        ("review", sent),
    )
    for k, w in shaped:
        if (h := _held(own, w, k, seen)) is not None:
            shape, within, held = k, w, h
            break
    if held is None:
        return None
    starts = (
        [held]
        if shape is None
        else [
            s
            for s in _starts(seen, found, within, shape)
            if s.ran[0].configuration == thread
        ]
    )
    offered = _offered(seen)
    head = offered(_head(seen, thread))
    timeline = _timeline(head, starts)
    at = next(i for i, g in enumerate(timeline) if g.point.started == started)
    ran = offered(resolve(seen.store.get, timeline[at].digest, Skeleton))
    valued = {v for g in timeline for v in g.values}
    views = tuple(v for v in head if v in ran and v in valued)
    before = timeline[at - 1] if at else None
    runs = sorted(
        [GatheredRun(o.ran.run, o.ran.language, False) for o in held.replicates]
        + [GatheredRun(o.ran.run, o.ran.language, True) for o in held.repeats.values()],
        key=lambda r: (r.language or "", r.repeat),
    )
    rows: list[GatheredCase] = []
    for case in sorted({i.case for o in held.replicates for i in o.ran.items} | within):
        original = next((o for o in held.replicates if case in o.ran.cases), None)
        repeat = None if original is None else held.repeats.get(original.ran.run)
        mine = {} if original is None else _scored(original, case)
        theirs = {} if repeat is None else _scored(repeat, case)
        rows.append(
            GatheredCase(
                case=case,
                language=None if original is None else original.ran.language,
                answered=original is not None
                and any(i.case == case and not i.failed for i in original.ran.items),
                similarity={}
                if original is None or repeat is None
                else {
                    v: s
                    for v in views
                    if (s := _similarity(original, repeat, case, v, mine, theirs))
                },
                value={}
                if original is None
                else {
                    v: x for (c, v), x in _merged(original, repeat).items() if c == case
                },
                replicates=mine,
                repeat={v: by[0] for v, by in theirs.items()},
                before={}
                if before is None
                else {v: by[case] for v, by in before.values.items() if case in by},
            )
        )
    return Begun(
        thread,
        shape,
        within,
        views,
        timeline[at],
        before,
        tuple(runs),
        tuple(sorted(rows, key=lambda r: r.case not in within)),
    )


def _said(o: Observed, case: str, replicate: int) -> Sent | None:
    return next(
        (
            i
            for i in o.ran.items
            if i.case == case and i.replicate == replicate and i.said
        ),
        None,
    )


def _repeated(original: Observed, repeat: Observed) -> int:
    return len(original.ran.seeds) - len(repeat.ran.seeds)


def _similarity(
    original: Observed,
    repeat: Observed,
    case: str,
    view: View,
    mine: dict[View, tuple[Scored, ...]],
    theirs: dict[View, tuple[Scored, ...]],
) -> Similarity | None:
    at = _repeated(original, repeat)
    said, again = _said(original, case, at), _said(repeat, case, 0)
    one = next((s for s in mine.get(view, ()) if s.replicate == at), None)
    other = next((s for s in theirs.get(view, ()) if s.replicate == 0), None)
    return similarity(
        None if said is None else (said.said, said.read),
        None if again is None else (again.said, again.read),
        None if one is None else one.value,
        None if other is None else other.value,
    )


def similarity(
    said: tuple[str | None, str | None] | None,
    again: tuple[str | None, str | None] | None,
    value: float | None,
    other: float | None,
) -> Similarity | None:
    """How alike two answers to one request are, each given by what
    `observed.digests` makes of it and its value under a view: None where either said
    nothing, or where they differ in words and either has no value."""
    if said is None or again is None or None in (said[0], again[0]):
        return None
    if said[0] == again[0]:
        return "identical"
    if said[1] == again[1]:
        return "equal"
    if value is None or other is None:
        return None
    return "similar" if value == other else "different"


def _scored(o: Observed, case: str) -> dict[View, tuple[Scored, ...]]:
    found: dict[View, list[Scored]] = {}
    for s in o.scores:
        for c, replicate, view, value in s.values:
            if c == case and value is not None:
                found.setdefault((s.scorer, view), []).append(
                    Scored(value, s.score, o.ran.run, replicate, _seed(o, replicate))
                )
    return {v: tuple(sorted(by, key=lambda s: s.replicate)) for v, by in found.items()}


def _head(seen: Seen, thread: int) -> Skeleton:
    edit, _ = seen.thread(thread, "configuration")
    return resolve(seen.store.get, edit.digest, Skeleton)


def _offered(seen: Seen) -> Callable[[Skeleton], tuple[View, ...]]:
    scorers = [s for _, _, s in seen.scorers()]

    def offered(skeleton: Skeleton) -> tuple[View, ...]:
        return tuple(
            (s.digest, i)
            for s in scorers
            for i, v in enumerate(s.views)
            if v.offered_by(skeleton.output_schema)
        )

    return offered


def _starts(
    seen: Seen, found: Sequence[Observed], within: AbstractSet[str], shape: Shape | None
) -> list[_Start]:
    starts: dict[tuple[int, UUID], list[Observed]] = {}
    for o in found:
        if o.ran.configuration is not None:
            starts.setdefault((o.ran.configuration, o.ran.started_with), []).append(o)
    return [s for each in starts.values() if (s := _held(each, within, shape, seen))]


# Policy: a start is held in a shape only as it could have been made in it, its runs of
# the cases within alone, each on as many seeds as a seeding holds and of no parts
# replaced; held in none, each of its runs is an original.
def _held(
    each: list[Observed], within: AbstractSet[str], shape: Shape | None, seen: Seen
) -> _Start | None:
    if not all(set(o.ran.cases) <= within for o in each):
        return None
    if shape is None:
        replicates = tuple(sorted(each, key=lambda o: o.ran.at))
        repeats: dict[UUID, Observed] = {}
    else:
        seedings = _SHAPES[shape]
        sizes = {s.seeds for s in seedings}
        if not all(len(o.ran.seeds) in sizes and not o.ran.replaced for o in each):
            return None
        by_run = {o.ran.run: o for o in each}
        held = gather(
            Center(component=each[0].ran.skeleton),
            seedings,
            [
                (o.ran.skeleton, o.ran.run, o.ran.trial)
                for o in sorted(each, key=lambda o: o.ran.at)
            ],
            seen.store.get,
        )
        if held is None:
            return None
        fills = held.fills()
        replicates = tuple(by_run[g["original"].run] for g in fills if "original" in g)
        repeats = {
            by_run[g["original"].run].ran.run: by_run[g["repeat"].run]
            for g in fills
            if "original" in g and "repeat" in g
        }
    if not replicates:
        return None
    return _Start(
        tuple(o.ran for o in each),
        replicates,
        repeats,
        _point(each, replicates, repeats, within),
        {o.ran.run: o.unscored for o in each if o.unscored},
    )


def _point(
    each: list[Observed],
    replicates: tuple[Observed, ...],
    repeats: dict[UUID, Observed],
    within: AbstractSet[str],
) -> Point:
    first = min((o.ran for o in each), key=lambda r: r.at)
    means: dict[View, list[float]] = {}
    spread: dict[View, list[float]] = {}
    alike = [0, 0]
    languages: Counter[str | None] = Counter()
    for o in replicates:
        languages.update({o.ran.language: len(o.ran.cases)})
        repeat = repeats.get(o.ran.run)
        for (_, view), value in _merged(o, repeat).items():
            means.setdefault(view, []).append(value)
        if repeat is None:
            continue
        offset = _repeated(o, repeat)
        for k in range(len(repeat.ran.seeds)):
            again = _values(repeat, k)
            for at, value in _values(o, offset + k).items():
                if at in again:
                    spread.setdefault(at[1], []).append(abs(value - again[at]))
        said = {(i.case, i.replicate + offset): i.said for i in repeat.ran.items}
        for i in o.ran.items:
            if i.said is not None and said.get((i.case, i.replicate)) is not None:
                alike[1] += 1
                alike[0] += i.said == said[(i.case, i.replicate)]
    items = [i for o in each for i in o.ran.items]
    tokens = [i.tokens for i in items if i.tokens is not None]
    return Point(
        started=first.started_with,
        at=first.at,
        version=first.version or 0,
        means={v: mean(xs) for v, xs in means.items()},
        spread={v: mean(xs) for v, xs in spread.items()},
        alike=(alike[0], alike[1]),
        languages=dict(languages),
        failed=sum(i.failed for i in items) / len(items) if items else 0.0,
        seconds=mean(i.seconds for i in items) if items else 0.0,
        tokens=mean(tokens) if tokens else None,
        stale=any(o.unscored for o in each),
        missing=len(
            within - {i.case for o in replicates for i in o.ran.items if not i.failed}
        ),
    )


def _values(o: Observed, replicate: int) -> dict[tuple[str, View], float]:
    return {
        (case, (s.scorer, view)): value
        for s in o.scores
        for case, at, view, value in s.values
        if value is not None and at == replicate
    }


def _seed(o: Observed, replicate: int) -> int | None:
    return None if o.ran.greedy else o.ran.seeds[replicate]


# Policy: items that send the same request, as a repeat and the replicate it repeats do,
# and a greedy run's replicates, are averaged first, so that a request counts once
# however much it decides what is answered, and each answer still counts.
def _merged(o: Observed, repeat: Observed | None) -> dict[tuple[str, View], float]:
    found: dict[tuple[str, View], dict[int | None, list[float]]] = {}
    for x in [o] if repeat is None else [o, repeat]:
        for s in x.scores:
            for case, at, view, value in s.values:
                if value is not None:
                    by = found.setdefault((case, (s.scorer, view)), {})
                    by.setdefault(_seed(x, at), []).append(value)
    return {k: mean(mean(xs) for xs in by.values()) for k, by in found.items()}


def _by_case(starts: Sequence[_Start]) -> dict[View, dict[str, list[float]]]:
    found: dict[View, dict[str, list[float]]] = {}
    for s in starts:
        for o in s.replicates:
            for (case, view), value in _merged(o, s.repeats.get(o.ran.run)).items():
                found.setdefault(view, {}).setdefault(case, []).append(value)
    return found


def _paired(
    views: Sequence[View],
    before: dict[View, dict[str, float]],
    after: dict[View, dict[str, float]],
) -> dict[View, Estimate]:
    found: dict[View, Estimate] = {}
    for v in views:
        then, now = before.get(v, {}), after.get(v, {})
        diffs = [now[c] - then[c] for c in now if c in then]
        if (e := estimate(diffs)) is not None:
            found[v] = e
    return found


def estimate(values: Sequence[float]) -> Estimate | None:
    """The mean of values, one a case, with Student's t interval over them: a case's
    replicates aren't independent draws of how a configuration fares, so they are
    averaged before they get here. None for none."""
    if not values:
        return None
    if len(values) < 2:
        return Estimate(values[0], None, 1)
    half = t975(len(values) - 1) * stdev(values) / math.sqrt(len(values))
    return Estimate(mean(values), half, len(values))


_T975 = tuple(
    t
    for row in (
        (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228),
        (2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086),
        (2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042),
    )
    for t in row
)


def t975(df: int) -> float:
    """Student's t at 0.975 for `df` degrees of freedom: tabled to 30, then by the
    Cornish-Fisher expansion, within 0.001."""
    if df < 1:
        raise ValueError(f"df must be at least 1, not {df}")
    if df <= len(_T975):
        return _T975[df - 1]
    z = 1.959964
    return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)

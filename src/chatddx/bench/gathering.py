from collections.abc import Collection, Hashable, Mapping
from datetime import datetime
from uuid import UUID

from chatddx.catalog import Subject, read
from chatddx.factors.base import resolve
from chatddx.factors.gatherer import gather
from chatddx.factors.gathering import Center, Gathering, Seeding
from chatddx.factors.trial import Trial
from chatddx.ledger import RunStarted

from .seen import Seen


def gathering(
    seen: Seen,
    center: Center,
    seedings: tuple[Seeding, ...],
    started_with: UUID | None = None,
    among: Collection[UUID] | None = None,
) -> Gathering | None:
    """The person's runs about the center gathered into the seedings, a fill for each
    configuration they varied and the latest run first, kept to those started with
    `started_with` and among `among` when given. A component's runs are those whose
    trial or a score reaches it, a seed's those whose trial holds it. Reads the
    person's runs twice for a component and once for a seed, and each run's trial for
    a seed and its configuration's edit."""
    if center.component is None:
        runs = [
            r
            for r in seen.runs(started_with=started_with)
            if center.seed in resolve(seen.store.get, r.trial, Trial).seeds
        ]
    else:
        reaching = seen.runs(reaching=center.component, started_with=started_with)
        scored = seen.runs(scored_by=center.component, started_with=started_with)
        runs = list({r.run: r for r in (*reaching, *scored)}.values())
    if among is not None:
        runs = [r for r in runs if r.run in among]
    abouts = read.abouts(seen.rows, [Subject(run=r.run) for r in runs])
    found: list[tuple[Hashable, UUID, str]] = []
    for r in sorted(runs, key=lambda r: r.at, reverse=True):
        about = abouts[Subject(run=r.run)]
        edit = None if about.varied is None else seen.rows.edit(about.varied)
        key = r.trial if edit is None else edit.thread
        found.append((key, r.run, r.trial))
    return gather(center, seedings, found, seen.store.get)


# Policy: what is plotted of a case under a configuration is the runs started together
# with its latest run reaching it, those of them reaching it, so that whatever started
# it, a review's 3+1, a baseline or a trial of many cases, the latest start stands for
# the case.
def gatherings(
    seen: Seen, cases: Collection[str]
) -> dict[tuple[str, int], tuple[UUID, list[RunStarted]]]:
    """Each case's latest gathering under each configuration the person varied and ran
    it under, by case and the configuration's thread: the run that began it, and its
    runs, the latest first. Reads the person's runs, their catalog rows and each one's
    trial."""
    runs = seen.runs()
    abouts = read.abouts(seen.rows, [Subject(run=r.run) for r in runs])
    latest: dict[tuple[str, int], tuple[datetime, UUID]] = {}
    together: dict[tuple[str, int, UUID], list[RunStarted]] = {}
    for r in runs:
        about = abouts[Subject(run=r.run)]
        varied = None if about.varied is None else seen.rows.edit(about.varied)
        if varied is None:
            continue
        first = about.started_with or r.run
        for case in set(resolve(seen.store.get, r.trial, Trial).cases) & set(cases):
            at = (case, varied.thread)
            together.setdefault((*at, first), []).append(r)
            if at not in latest or latest[at][0] < r.at:
                latest[at] = (r.at, first)
    return {
        at: (first, sorted(together[(*at, first)], key=lambda r: r.at, reverse=True))
        for at, (_, first) in latest.items()
    }


# Policy: a start stands for a gathering only in the shape it could have been made in,
# its runs of the gathering's cases alone, each on as many seeds as a seeding holds, so
# that a review of a case and a baseline over many don't stand for each other.
def latest_starts(
    seen: Seen,
    cases: Collection[str],
    seedings: tuple[Seeding, ...],
    compiled: Mapping[int, str] | None = None,
) -> dict[int, list[RunStarted]]:
    """Under each configuration the person varied, the runs of its latest start in the
    seedings' shape on the cases, each a trial of none but the cases on as many seeds
    as a seeding holds, and, for a configuration in `compiled`, of a version that
    compiles to the skeleton named; by the configuration's thread, the latest run
    first. Reads the person's runs, their catalog rows and each one's trial."""
    within = set(cases)
    sizes = {s.seeds for s in seedings}
    runs = seen.runs()
    abouts = read.abouts(seen.rows, [Subject(run=r.run) for r in runs])
    starts: dict[tuple[int, UUID], list[RunStarted]] = {}
    for r in runs:
        about = abouts[Subject(run=r.run)]
        varied = None if about.varied is None else seen.rows.edit(about.varied)
        if varied is None or (
            compiled is not None
            and varied.thread in compiled
            and compiled[varied.thread] != varied.digest
        ):
            continue
        first = about.started_with or r.run
        starts.setdefault((varied.thread, first), []).append(r)
    latest: dict[int, list[RunStarted]] = {}
    for (thread, _), each in starts.items():
        trials = [resolve(seen.store.get, r.trial, Trial) for r in each]
        if not all(set(t.cases) <= within and len(t.seeds) in sizes for t in trials):
            continue
        held = latest.get(thread)
        if held is None or max(r.at for r in held) < max(r.at for r in each):
            latest[thread] = each
    return {
        thread: sorted(each, key=lambda r: r.at, reverse=True)
        for thread, each in latest.items()
    }

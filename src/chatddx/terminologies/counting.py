from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import JsonValue

from chatddx.factors.base import Invalid, resolve
from chatddx.factors.request import Skeleton
from chatddx.factors.scoring import Expectation, Scorer, Scoring
from chatddx.factors.select import field
from chatddx.factors.trial import Trial
from chatddx.runner import outcome
from chatddx.scorers.answer import read
from chatddx.scorers.patterns import Pattern
from chatddx.store import Store

from .likeness import Likeness
from .terminology import Terminology, normalized

# Scope: the fields of a case's expectation that name a diagnosis, by the metrics that
# read a list of them: one that reads prose would have its diagnoses found in it first.
FIELDS = ("diagnosis", "dont_miss")
_RANKED = {"reciprocal_rank": True, "mentions": False}


@dataclass(frozen=True)
class Listing:
    """The diagnoses a view picked from an answer, in order, and each voice's pattern
    for what they should be."""

    run: UUID
    answer: tuple[str, int]
    texts: tuple[str, ...]
    patterns: tuple[str, ...]
    ranked: bool


@dataclass(frozen=True)
class Stored:
    """What the store's runs hold to count, oldest run first. `unread` counts the answers
    that don't read by how their calls went and the HTTP status they ended in."""

    listings: tuple[Listing, ...]
    runs: int
    unscored: int
    read: int
    unread: dict[tuple[str, int | None], int]
    lined: int


@dataclass(frozen=True)
class Tally:
    """How many distinct texts a person would be asked about under a metric, how many
    of the answers' texts they are, how many distinct ones were first seen in the later
    half of the runs, and how many distinct ones would be assumed instead."""

    queued: int
    seen: int
    late: int
    assumed: int


@dataclass(frozen=True)
class Count:
    texts: int
    distinct: int
    known: int
    ambiguous: int
    late: int
    patterns: int
    guessed: int
    by_metric: dict[str, Tally]


def stored(store: Store, lines: bool = False) -> Stored:
    """The listings of each finished run, by the scorers of its scores: of answers that
    list diagnoses in a structure, and with `lines` of text too, each line taken for one.
    Reads every such run's items, which hold the answers."""
    listings: dict[Listing, None] = {}
    runs = store.started(store.finished_runs())
    unscored = readable = 0
    unread: Counter[tuple[str, int | None]] = Counter()
    lined: set[tuple[UUID, str, int]] = set()
    for started in sorted(runs, key=lambda r: (r.at, r.run)):
        scorings = {s.scoring for s in store.scores_of(started.run)}
        if not scorings:
            unscored += 1
            continue
        trial = resolve(store.get, started.trial, Trial)
        skeleton = resolve(store.get, trial.skeleton, Skeleton)
        views = [v for s in sorted(scorings) for v in _views(store, s)]
        for item in store.run(started.run).items:
            answer = read(skeleton, item.calls[-1].response if item.calls else None)
            if answer.value is None:
                went, _ = outcome(skeleton, item)
                unread[went, item.calls[-1].status] += 1
                continue
            readable += 1
            for pick, ranked, by_line, by_case in views:
                if by_line and not lines:
                    lined.add((started.run, item.key.case, item.key.replicate))
                    continue
                patterns = by_case.get(item.key.case, ())
                texts = [t for t in pick(answer.value) if isinstance(t, str)]
                if patterns and texts:
                    key = (item.key.case, item.key.replicate)
                    listing = Listing(started.run, key, tuple(texts), patterns, ranked)
                    listings[listing] = None
    return Stored(
        tuple(listings),
        len(runs) - unscored,
        unscored,
        readable,
        dict(unread.most_common()),
        len(lined),
    )


type _View = tuple[
    Callable[[JsonValue], list[JsonValue]], bool, bool, dict[str, tuple[str, ...]]
]


def _views(store: Store, ref: str) -> list[_View]:
    scoring = resolve(store.get, ref, Scoring)
    scorer = resolve(store.get, scoring.scorer, Scorer)
    heard = scoring.heard(store.get)
    found: list[_View] = []
    for i, view in enumerate(scorer.views):
        named = field(view.expectation)
        if view.judge or named not in FIELDS or view.metric not in _RANKED:
            continue
        by_case: dict[str, tuple[str, ...]] = {}
        for case, voices in heard.items():
            given = [
                pattern
                for voice in voices
                if i in voice.views
                for target in view.expectation_items(
                    resolve(store.get, voice.expectation, Expectation).data
                )
                if (pattern := _pattern(target)) is not None
            ]
            by_case[case] = tuple(dict.fromkeys(given))
        by_line = view.split is not None
        found.append((view.output_items, _RANKED[view.metric], by_line, by_case))
    return found


def _pattern(target: JsonValue) -> str | None:
    found = target.get("pattern") if isinstance(target, dict) else target
    if not isinstance(found, str):
        return None
    try:
        _ = Pattern(found)
    except Invalid:
        return None
    return found


def counted(
    terminology: Terminology,
    listings: Sequence[Listing],
    told: Callable[[int, int], None] | None = None,
) -> Count:
    """How the listings' texts would be identified, and how many would be queued since
    what they name decides what a view comes to. Searches once for each distinct text
    and holds the terminology's likeness in memory; `told` is given how many are done, of
    how many, after each."""
    likeness = Likeness(terminology)
    targets = _Targets(terminology, likeness)
    runs = list(dict.fromkeys(listing.run for listing in listings))
    later = set(runs[(len(runs) + 1) // 2 :])
    concepts: dict[str, frozenset[str]] = {}
    known: set[str] = set()
    ambiguous: set[str] = set()
    early: set[str] = set()
    seen: set[tuple[UUID, tuple[str, int], str]] = set()
    asked: dict[str, set[str]] = {metric: set() for metric in _METRICS}
    for listing in listings:
        for words in map(normalized, listing.texts):
            seen.add((listing.run, listing.answer, words))
            if listing.run not in later:
                early.add(words)
    distinct = sorted({words for _, _, words in seen})
    for done, words in enumerate(distinct, 1):
        exact = terminology.named(words)
        if len(exact) == 1:
            known.add(words)
        elif exact:
            ambiguous.add(words)
        concepts[words] = exact or frozenset(
            p.concept for p in likeness.proposed(words)
        )
        if told is not None:
            told(done, len(distinct))
    worths: dict[tuple[str, str, str], float] = {}

    def worth(metric: str, pattern: str, concept: str) -> float:
        key = (metric, pattern, concept)
        if key not in worths:
            worths[key] = _METRICS[metric](terminology, targets.of(pattern), concept)
        return worths[key]

    for listing in listings:
        texts = [normalized(t) for t in listing.texts]
        for pattern in listing.patterns:
            _ = targets.of(pattern)
            for metric in _METRICS:
                by_rank = listing.ranked and metric in _BY_RANK
                values = [
                    {
                        worth(metric, pattern, c) / (rank if by_rank else 1)
                        for c in concepts[words]
                    }
                    or {0.0}
                    for rank, words in enumerate(texts, 1)
                ]
                asked[metric] |= {texts[i] for i in deciding(values)}
    return Count(
        texts=len(seen),
        distinct=len(concepts),
        known=len(known),
        ambiguous=len(ambiguous),
        late=len(concepts.keys() - early),
        patterns=len(targets.held),
        guessed=len(targets.guessed),
        by_metric={
            metric: Tally(
                queued=len(queued),
                seen=sum(words in queued for _, _, words in seen),
                late=len(queued - early),
                assumed=len(concepts.keys() - known - queued),
            )
            for metric, queued in asked.items()
        },
    )


def deciding(values: Sequence[Iterable[float]]) -> list[int]:
    """Which of a listing's texts decide what the view comes to, each given what it may
    be worth and the view being worth the most of them: those that may be worth more than
    the view is without them."""
    held = [(min(v), max(v)) for v in values]
    least = max((low for low, _ in held), default=0.0)
    return [i for i, (_, high) in enumerate(held) if high > least]


def _named(terminology: Terminology, targets: frozenset[str], concept: str) -> float:
    return 1.0 if terminology.ancestors(concept) & targets else 0.0


def _related(terminology: Terminology, targets: frozenset[str], concept: str) -> float:
    return max(
        (terminology.relatedness(target, concept) for target in targets), default=0.0
    )


_METRICS: dict[str, Callable[[Terminology, frozenset[str], str], float]] = {
    "naming the diagnosis": _named,
    "relatedness": _related,
}
_BY_RANK = frozenset(("naming the diagnosis",))


# Scope: a stand-in for the concept a target will hold, till it does: what the pattern's
# alternatives are looked up as, or else what the likest of them is most like.
class _Targets:
    def __init__(self, terminology: Terminology, likeness: Likeness) -> None:
        self._terminology: Terminology = terminology
        self._likeness: Likeness = likeness
        self.held: dict[str, frozenset[str]] = {}
        self.guessed: set[str] = set()

    def of(self, pattern: str) -> frozenset[str]:
        if pattern not in self.held:
            self.held[pattern] = self._read(pattern)
        return self.held[pattern]

    def _read(self, pattern: str) -> frozenset[str]:
        examples = [
            Pattern(a).example(lambda _: 0) for a in Pattern(pattern).alternatives()
        ]
        exact = frozenset(c for e in examples for c in self._terminology.named(e))
        if exact:
            return exact
        self.guessed.add(pattern)
        proposed = [p for e in examples for p in self._likeness.proposed(e, 1)]
        likest = max(proposed, key=lambda p: p.likeness, default=None)
        return frozenset() if likest is None else frozenset((likest.concept,))

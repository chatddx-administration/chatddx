import random
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from typing import NamedTuple

from chatddx.scorers.patterns import Pattern

from .coding import Ask, picked, rewritten, shortlist
from .counting import Listing, Targets
from .likeness import Likeness
from .terminology import Term, Terminology, normalized

_DRAW = 1
_MARKS = frozenset(("nos", "uns", "unspecified", "possible", "translation"))


@dataclass(frozen=True)
class Coder:
    """A model that codes texts: how it is asked, and how many questions at once."""

    name: str
    ask: Ask
    capacity: int = 1


class Mistake(NamedTuple):
    """A synonym, what it is, and what both coders picked, by name."""

    text: str
    concept: str
    picked: tuple[str, ...]


@dataclass(frozen=True)
class Key:
    """How the coders did on synonyms hidden from the terminology, whose concepts it
    says: `near` is a broader or narrower concept, or the right one among others. Where
    both picked the same, `credited` counts those that would name a target the synonym
    doesn't, and `missed` those that wouldn't name one it does. None of it is of the
    answers, so nor are `mistaken`, what both got wrong, and `unlisted`."""

    synonyms: int
    listed: int
    right: dict[str, int]
    near: dict[str, int]
    none: dict[str, int]
    unread: dict[str, int]
    agreed: int
    agreed_right: int
    agreed_near: int
    credited: int
    missed: int
    mistaken: tuple[Mistake, ...]
    unlisted: tuple[Mistake, ...]


@dataclass(frozen=True)
class Agreement:
    """How the coders did on the answers' texts that the terminology doesn't know, of
    which `drawn` were put to them. `deciding` counts the texts they code differently
    where that decides whether an answer names its target. Of those they code the same,
    `by_pattern` counts the ones that a target's pattern matches and the concept isn't of,
    and `by_concept` the other way around."""

    unknown: int
    drawn: int
    same: int
    none: int
    kin: int
    one: int
    apart: int
    unread: int
    deciding: int
    by_pattern: int
    by_concept: int


@dataclass(frozen=True)
class Hidden:
    text: str
    concept: str


def texts(terminology: Terminology, listings: Sequence[Listing]) -> dict[str, str]:
    """Each distinct text that isn't the term of one concept, by its words, as it was
    first written."""
    found: dict[str, str] = {}
    for listing in listings:
        for text in listing.texts:
            if (words := normalized(text)) and len(terminology.named(words)) != 1:
                _ = found.setdefault(words, text)
    return found


def hidden(
    terminology: Terminology, targets: Iterable[frozenset[str]], count: int
) -> tuple[tuple[Hidden, ...], Terminology]:
    """Synonyms drawn at random, one a concept, those of the targets and what shares a
    parent with them, kinds included, before any other's; and the terminology without
    them, nor any term of the concept that holds all their words. Reads every term."""
    parents = {
        parent
        for target in targets
        for concept in target
        for parent in terminology.concepts[concept]
    } - {terminology.root}
    near = {c for c in terminology.concepts if terminology.ancestors(c) & parents}
    by_concept: dict[str, list[Term]] = {}
    for term in terminology.terms:
        by_concept.setdefault(term.concept, []).append(term)
    draw = random.Random(_DRAW)
    first, rest = sorted(near), sorted(by_concept.keys() - near)
    draw.shuffle(first)
    draw.shuffle(rest)
    chosen: list[Hidden] = []
    without: set[Term] = set()
    for concept in (*first, *rest):
        if len(chosen) == count:
            break
        held = by_concept.get(concept, [])
        name = _bag(terminology.name(concept))
        synonyms = sorted(
            t
            for t in held
            if t.use == "accepted"
            and (bag := _bag(t.text))
            and not bag <= name
            and terminology.named(t.text) == frozenset((concept,))
        )
        if synonyms:
            term = draw.choice(synonyms)
            chosen.append(Hidden(term.text, concept))
            without |= {t for t in held if _bag(t.text) >= _bag(term.text)}
    left = tuple(t for t in terminology.terms if t not in without)
    return tuple(chosen), replace(terminology, terms=left)


def _bag(text: str) -> frozenset[str]:
    return frozenset(normalized(text).split()) - _MARKS


def keyed(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    synonyms: Sequence[Hidden],
    targets: Sequence[frozenset[str]],
    likeness: Likeness,
    told: Callable[[int, int], None],
) -> Key:
    """Puts each synonym to each coder, twice, with concepts proposed by the likeness,
    which is to be of the terminology without the synonyms."""
    lists, picks = coded(
        coders, terminology, [s.text for s in synonyms], likeness, told
    )
    right: Counter[str] = Counter()
    near: Counter[str] = Counter()
    none: Counter[str] = Counter()
    unread: Counter[str] = Counter()
    agreed = agreed_right = agreed_near = credited = missed = 0
    mistaken: list[Mistake] = []
    unlisted: list[Mistake] = []

    def mistake(synonym: Hidden, pick: frozenset[str]) -> Mistake:
        names = tuple(sorted(map(terminology.name, pick)))
        return Mistake(synonym.text, terminology.name(synonym.concept), names)

    for n, synonym in enumerate(synonyms):
        truth = frozenset((synonym.concept,))
        for coder in coders:
            pick = picks[coder.name][n]
            if pick is None:
                unread[coder.name] += 1
            elif not pick:
                none[coder.name] += 1
            elif pick == truth:
                right[coder.name] += 1
            elif _kin(terminology, pick, truth):
                near[coder.name] += 1
        one, other = (picks[c.name][n] for c in coders)
        if one and one == other:
            agreed += 1
            if one == truth:
                agreed_right += 1
            elif _kin(terminology, one, truth):
                agreed_near += 1
            else:
                mistaken.append(mistake(synonym, one))
            is_ = [_names(terminology, truth, t) for t in targets]
            said = [_names(terminology, one, t) for t in targets]
            credited += any(s and not i for i, s in zip(is_, said, strict=True))
            missed += any(i and not s for i, s in zip(is_, said, strict=True))
        if synonym.concept not in lists[n]:
            unlisted.append(mistake(synonym, frozenset()))
    return Key(
        synonyms=len(synonyms),
        listed=len(synonyms) - len(unlisted),
        right=dict(right),
        near=dict(near),
        none=dict(none),
        unread=dict(unread),
        agreed=agreed,
        agreed_right=agreed_right,
        agreed_near=agreed_near,
        credited=credited,
        missed=missed,
        mistaken=tuple(mistaken),
        unlisted=tuple(unlisted),
    )


def agreement(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    unknown: Mapping[str, str],
    listings: Sequence[Listing],
    count: int,
    likeness: Likeness,
    told: Callable[[int, int], None],
) -> Agreement:
    """Draws `count` of the texts at random and puts each to each coder, twice. The texts
    are sensitive, and the coders are sent them."""
    words = sorted(unknown)
    drawn = random.Random(_DRAW).sample(words, min(count, len(words)))
    _, picks = coded(coders, terminology, [unknown[w] for w in drawn], likeness, told)
    patterns: dict[str, set[str]] = {}
    for listing in listings:
        for text in listing.texts:
            patterns.setdefault(normalized(text), set()).update(listing.patterns)
    targets = Targets(terminology, likeness)
    found: Counter[str] = Counter()
    for n, text in enumerate(drawn):
        one, other = (picks[c.name][n] for c in coders)
        if one is None or other is None:
            found["unread"] += 1
            continue
        wanted = sorted(patterns[text])
        if one == other:
            found["same" if one else "none"] += 1
            by = [
                (
                    Pattern(p).find(unknown[text]) is not None,
                    _names(terminology, one, targets.of(p)),
                )
                for p in wanted
            ]
            found["by_pattern"] += any(pattern and not named for pattern, named in by)
            found["by_concept"] += any(named and not pattern for pattern, named in by)
            continue
        if not one or not other:
            found["one"] += 1
        else:
            found["kin" if _kin(terminology, one, other) else "apart"] += 1
        found["deciding"] += any(
            _names(terminology, one, t) != _names(terminology, other, t)
            for t in map(targets.of, wanted)
        )
    return Agreement(
        unknown=len(words),
        drawn=len(drawn),
        same=found["same"],
        none=found["none"],
        kin=found["kin"],
        one=found["one"],
        apart=found["apart"],
        unread=found["unread"],
        deciding=found["deciding"],
        by_pattern=found["by_pattern"],
        by_concept=found["by_concept"],
    )


def _names(
    terminology: Terminology, picks: frozenset[str], targets: frozenset[str]
) -> bool:
    return any(terminology.ancestors(p) & targets for p in picks)


def _kin(
    terminology: Terminology, some: frozenset[str], others: frozenset[str]
) -> bool:
    return _names(terminology, some, others) or _names(terminology, others, some)


def coded(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    asked: Sequence[str],
    likeness: Likeness,
    told: Callable[[int, int], None],
) -> tuple[list[tuple[str, ...]], dict[str, list[frozenset[str] | None]]]:
    """Each text's shortlist, from it and what every coder rewrites it as, and what each
    coder picks from it. `told` is given how many questions are answered, of how many.
    Raises what a coder's asking raises, once no question is under way."""
    guard = threading.Lock()
    done = 0
    of = 2 * len(coders) * len(asked)

    def answered() -> None:
        nonlocal done
        with guard:
            done += 1
            told(done, of)

    names = _each(coders, len(asked), lambda c, n: rewritten(c.ask, asked[n]), answered)
    lists = [
        shortlist(
            likeness, (text, *(r for c in coders for r in names[c.name][n] or ()))
        )
        for n, text in enumerate(asked)
    ]
    picks = _each(
        coders,
        len(asked),
        lambda c, n: picked(c.ask, terminology, asked[n], lists[n], c.name),
        answered,
    )
    return lists, picks


def _each[T](
    coders: Sequence[Coder],
    count: int,
    question: Callable[[Coder, int], T],
    answered: Callable[[], None],
) -> dict[str, list[T]]:
    pools = {c.name: ThreadPoolExecutor(c.capacity, "chatddx-coder") for c in coders}
    try:
        asked: dict[str, list[Future[T]]] = {
            c.name: [pools[c.name].submit(question, c, n) for n in range(count)]
            for c in coders
        }
        for future in as_completed([f for fs in asked.values() for f in fs]):
            _ = future.result()
            answered()
        return {name: [f.result() for f in futures] for name, futures in asked.items()}
    finally:
        for pool in pools.values():
            pool.shutdown(cancel_futures=True)

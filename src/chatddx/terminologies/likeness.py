import math
from array import array
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import NamedTuple

from .terminology import Terminology, normalized

_GRAM = 3
# Accommodating for: logarithms that differ in the last digits between machines.
_DIGITS = 6


class Proposal(NamedTuple):
    concept: str
    likeness: float
    words: str


class Likeness:
    """Finds the concepts whose terms are written most like a text, by the sequences of
    three letters they share, rare ones counting for more. Building it reads every term
    looked up and takes some seconds for two hundred thousand of them, and a search a
    fifth of one; it is held in memory."""

    def __init__(self, terminology: Terminology) -> None:
        self._terms: list[tuple[str, frozenset[str]]] = sorted(
            terminology.words.items(), key=lambda t: t[0]
        )
        self._within: dict[str, array[int]] = {}
        for at, (words, _) in enumerate(self._terms):
            for gram in _sequences(words):
                self._within.setdefault(gram, array("I")).append(at)
        self._weights: dict[str, float] = {
            gram: self._weight(len(set(within)))
            for gram, within in self._within.items()
        }
        self._lengths: array[float] = array(
            "d", (self._length(Counter(_sequences(words))) for words, _ in self._terms)
        )

    def proposed(self, text: str, limit: int = 5) -> list[Proposal]:
        """The concepts most like the text, the most like first, each by its term most
        like it: of likeness 1 when it has the same sequences, and never of none. Tells
        how it is written, not what it means."""
        asked = Counter(_sequences(normalized(text)))
        length = self._length(asked)
        shared: defaultdict[int, float] = defaultdict(float)
        for gram in sorted(asked):
            weight = asked[gram] * self._weights.get(gram, 0.0) ** 2
            for at in self._within.get(gram, ()):
                shared[at] += weight
        found: dict[str, Proposal] = {}
        for at, weight in shared.items():
            words, concepts = self._terms[at]
            likeness = round(weight / (length * self._lengths[at]), _DIGITS)
            for concept in concepts:
                held = found.get(concept)
                if held is None or (-likeness, words) < (-held.likeness, held.words):
                    found[concept] = Proposal(concept, likeness, words)
        ranked = sorted(found.values(), key=lambda p: (-p.likeness, p.words, p.concept))
        return ranked[:limit]

    def _weight(self, within: int) -> float:
        return math.log(1 + len(self._terms) / within)

    def _length(self, grams: Counter[str]) -> float:
        unknown = self._weight(1)
        weighed = (n * self._weights.get(g, unknown) for g, n in sorted(grams.items()))
        return math.sqrt(sum(w * w for w in weighed))


def _sequences(words: str) -> Iterator[str]:
    for word in words.split():
        padded = f"  {word} "
        for at in range(len(padded) - _GRAM + 1):
            yield padded[at : at + _GRAM]

import heapq
import math
from array import array
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import NamedTuple

from .terminology import Terminology, normalized

_GRAM = 3
# Accommodating for: logarithms that differ in the last digits between machines.
_DIGITS = 6
_LIKE = 0.3
_MANY = 3_000


class Proposal(NamedTuple):
    concept: str
    likeness: float
    words: str


class Likeness:
    """Finds the concepts whose terms are written most like a text, by the sequences of
    three letters they share, rare ones counting for more. Building it reads every term
    looked up and takes some seconds for two hundred thousand of them, and a search a
    fiftieth of one; it is held in memory."""

    def __init__(self, terminology: Terminology) -> None:
        self._terms: list[tuple[str, frozenset[str]]] = sorted(
            terminology.words.items(), key=lambda t: t[0]
        )
        # Accommodating for: some million words in the terms, of which a twentieth differ.
        # A sequence never spans two words, so what two texts share is the sum of what
        # their words do, reckoned once for each pair of words.
        self._using: dict[str, array[int]] = {}
        within: Counter[str] = Counter()
        for at, (words, _) in enumerate(self._terms):
            for word in words.split():
                self._using.setdefault(word, array("I")).append(at)
            within.update(set(_sequences(words)))
        self._weights: dict[str, float] = {
            gram: self._weight(n) for gram, n in within.items()
        }
        self._having: dict[str, Counter[str]] = {}
        for word in self._using:
            for gram, n in Counter(_sequences(word)).items():
                self._having.setdefault(gram, Counter())[word] = n
        self._lengths: array[float] = array(
            "d", (self._length(Counter(_sequences(words))) for words, _ in self._terms)
        )
        self._word_lengths: dict[str, float] = {
            word: self._length(Counter(_sequences(word))) for word in self._using
        }
        self._shared: dict[str, dict[str, float]] = {}
        self._split: list[tuple[str, ...]] = [
            tuple(words.split()) for words, _ in self._terms
        ]

    def proposed(self, text: str, limit: int = 5) -> list[Proposal]:
        """The concepts most like the text, the most like first, each by its term most
        like it: of likeness 1 when it has the same sequences, and never of none. Tells
        how it is written, not what it means."""
        asked = normalized(text)
        length = self._length(Counter(_sequences(asked)))
        by_word: defaultdict[str, float] = defaultdict(float)
        for word in sorted(asked.split()):
            for other, weight in self._sharing(word).items():
                by_word[other] += weight
        weighed = by_word.get
        split, lengths = self._split, self._lengths
        # Dependency: the terms are in the order of their words, so that those as like
        # the text are too.
        ranked = [
            (
                -round(
                    sum([weighed(w, 0.0) for w in split[at]]) / (length * lengths[at]),
                    _DIGITS,
                ),
                at,
            )
            for at in self._found(asked.split())
        ]
        heapq.heapify(ranked)
        found: dict[str, Proposal] = {}
        while ranked and len(found) < limit:
            likeness, at = heapq.heappop(ranked)
            words, concepts = self._terms[at]
            for concept in sorted(concepts - found.keys()):
                found[concept] = Proposal(concept, -likeness, words)
        return list(found.values())[:limit]

    # Policy: a term is found by a word that is like one of the text's, and that not many
    # terms have, unless the text has no such word, as "acute infection" may not. Every
    # term is then as like the text as it would be were all of them weighed.
    def _found(self, asked: list[str]) -> set[int]:
        like: dict[str, None] = {}
        for word in asked:
            length = self._length(Counter(_sequences(word)))
            for other, weight in self._sharing(word).items():
                if weight >= _LIKE * length * self._word_lengths[other]:
                    like[other] = None
        telling = [w for w in like if len(self._using[w]) <= _MANY]
        return {at for word in telling or like for at in self._using[word]}

    def _sharing(self, word: str) -> dict[str, float]:
        if word not in self._shared:
            found: defaultdict[str, float] = defaultdict(float)
            for gram, n in sorted(Counter(_sequences(word)).items()):
                weight = n * self._weights.get(gram, 0.0) ** 2
                for other, times in self._having.get(gram, Counter[str]()).items():
                    found[other] += times * weight
            self._shared[word] = dict(found)
        return self._shared[word]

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

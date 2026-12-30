from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import JsonValue

from chatddx.catalog import Edit
from chatddx.factors.base import Resolver, resolve
from chatddx.factors.scoring import Expectation, Scorer, Scoring, Voice
from chatddx.identity import ARCHIVE
from chatddx.scorers.scorer import Scored
from chatddx.scorers.shipped import read_by


@dataclass(frozen=True)
class Held:
    """Someone's live expectation of a case, by their login, with the data it was last
    based on where it is a fork of one of the same case."""

    owner: str
    edit: Edit
    data: JsonValue
    base: JsonValue | None

    @property
    def written(self) -> bool:
        """Whether the owner is a person who wrote any of it."""
        return self.owner != ARCHIVE and self.data != self.base


# Policy: on each view, whoever wrote what it reads has a voice, one each, so that the
# answer is held to every doctor alike; the archive's has it where nobody has, and a copy
# left as it was given never does. Those that all read the same are one.
def voices(scorer: Scorer, held: Sequence[Held]) -> list[Voice]:
    """The voices the case's expectations have on the scorer's views, each view having
    one or more, none without an expectation. Reads each expectation and its base by
    the scorer's code. Raises a LookupError when it isn't shipped."""
    if not held:
        return []
    reads = [read_by(scorer, h.data) for h in held]
    bases = [None if h.base is None else read_by(scorer, h.base) for h in held]
    heard: dict[int, list[int]] = {}
    for i, view in enumerate(scorer.views):
        says = [
            n
            for n, h in enumerate(held)
            if view.expectation_items(h.data) and not isinstance(reads[n][i], Scored)
        ]
        wrote = [
            n
            for n in says
            if held[n].owner != ARCHIVE
            and ((base := bases[n]) is None or base[i] != reads[n][i])
        ]
        given = [n for n in says if held[n].owner == ARCHIVE]
        speaking = wrote or (given or says or range(len(held)))[:1]
        if all(reads[n][i] == reads[speaking[0]][i] for n in speaking):
            speaking = speaking[:1]
        for n in speaking:
            heard.setdefault(n, []).append(i)
    return [
        Voice(expectation=held[n].edit.digest, views=tuple(views))
        for n, views in sorted(heard.items())
    ]


def heard(
    scorer: Scorer, scoring: Scoring, get: Resolver
) -> dict[str, list[Counter[str]]]:
    """What each of the scorer's views reads of the scoring's voices, by case: two
    scorings that read alike score alike."""
    found: dict[str, list[Counter[str]]] = {}
    for case, spoken in scoring.heard(get).items():
        by = found[case] = [Counter() for _ in scorer.views]
        for voice in spoken:
            data = resolve(get, voice.expectation, Expectation).data
            reads = read_by(scorer, data)
            for i in voice.views:
                by[i][repr(reads[i])] += 1
    return found

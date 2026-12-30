import pytest

from chatddx.terminologies import Terminology
from chatddx.terminologies.likeness import Likeness


@pytest.mark.parametrize(
    ("text", "concept"),
    [
        ("Glimmer lung-fever", "fake-lung-fever"),
        ("acute glimmerlungfeber", "fake-lung-fever"),
        ("glimmer fibrosis, suspected", "fake-fibrosis"),
        ("vinter glimmerfebr", "fake-winter-fever"),
    ],
)
def test_the_likest_concept_is_proposed_first(
    terminology: Terminology, text: str, concept: str
) -> None:
    assert Likeness(terminology).proposed(text)[0].concept == concept


def test_each_concept_is_proposed_once_by_its_likest_term(
    terminology: Terminology,
) -> None:
    found = Likeness(terminology).proposed("fever glimmer lung", 3)
    assert found[0] == ("fake-lung-fever", 1.0, "glimmer lung fever")
    assert len({p.concept for p in found}) == len(found) == 3
    assert [p.likeness for p in found] == sorted(
        (p.likeness for p in found), reverse=True
    )


def test_nothing_is_proposed_for_what_is_like_no_term(terminology: Terminology) -> None:
    likeness = Likeness(terminology)
    assert likeness.proposed("") == likeness.proposed("qqq") == []


def test_what_is_a_kind_of_the_target_is_related_in_full(
    terminology: Terminology,
) -> None:
    related = terminology.relatedness
    assert related("fake-fever", "fake-fever") == 1
    assert related("fake-fever", "fake-lung-fever") == 1
    assert related("fake-lung-fever", "fake-fever") == 0.5
    assert related("fake-fever", "fake-lung") == 0
    assert related("fake-fever", terminology.root) == 0

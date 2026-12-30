from datetime import UTC, datetime

from pydantic import JsonValue

from chatddx.bench.voices import Held, voices
from chatddx.catalog import Edit
from chatddx.factors.scoring import Scorer, View
from chatddx.identity import ARCHIVE
from chatddx.scorers import metrics

GIVEN: dict[str, JsonValue] = {
    "diagnosis": {"pattern": "a"},
    "warning": {"pattern": "b"},
}
SCORER = Scorer(
    entry_point="chatddx.scorers.metrics:score",
    version=metrics.score.version,
    expectation_schema="sha256:" + "0" * 64,
    views=(
        View(expectation="/diagnosis", metric="reciprocal_rank"),
        View(expectation="/warning", metric="mentions"),
    ),
)
NAMES = "0123456789abcdef"


def given(**changed: JsonValue) -> JsonValue:
    return {**GIVEN, **changed}


def held(owner: str, data: JsonValue, base: JsonValue | None = None) -> Held:
    digest = "sha256:" + NAMES[sum(owner.encode()) % 16] * 64
    edit = Edit(
        id=1,
        thread=1,
        digest=digest,
        compilation=None,
        based_on=None,
        by=1,
        at=datetime.now(UTC),
    )
    return Held(owner, edit, data, base)


def heard(*every: Held) -> dict[str, tuple[int, ...]]:
    owners = {h.edit.digest: h.owner for h in every}
    assert len(owners) == len(every)
    return {owners[v.expectation]: v.views for v in voices(SCORER, every)}


ORIGIN = held(ARCHIVE, GIVEN)


def test_the_archive_speaks_till_someone_writes_and_a_copy_never_does() -> None:
    assert heard() == {}
    assert heard(ORIGIN) == {ARCHIVE: (0, 1)}
    assert heard(ORIGIN, held("alice", GIVEN, GIVEN)) == {ARCHIVE: (0, 1)}
    assert heard(held("alice", GIVEN, GIVEN)) == {"alice": (0, 1)}


def test_whoever_wrote_what_a_view_reads_speaks_on_it() -> None:
    alice = held("alice", given(diagnosis={"pattern": "x"}), GIVEN)
    assert heard(ORIGIN, alice) == {ARCHIVE: (1,), "alice": (0,)}
    bob = held("bob", given(diagnosis={"pattern": "y"}, warning=False), GIVEN)
    assert heard(ORIGIN, alice, bob) == {"alice": (0,), "bob": (0, 1)}
    words = held("bob", given(diagnosis={"text": "in words"}), GIVEN)
    assert heard(ORIGIN, alice, words) == {ARCHIVE: (1,), "alice": (0,)}


def test_those_who_all_wrote_the_same_are_one_voice() -> None:
    agreed: JsonValue = {"diagnosis": {"pattern": "x"}}
    alice, bob = held("alice", agreed), held("bob", agreed)
    assert heard(ORIGIN, alice, bob) == {ARCHIVE: (1,), "alice": (0,)}
    dave = held("dave", {"diagnosis": {"pattern": "z"}})
    assert heard(alice, bob, dave) == {"alice": (0, 1), "bob": (0,), "dave": (0,)}

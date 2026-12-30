import sys
from pathlib import Path
from uuid import UUID

import pytest

from chatddx.cli import main
from chatddx.store.store import Connection, Store
from chatddx.terminologies import Terminology
from chatddx.terminologies.counting import Listing, counted, deciding, stored

FIRST, SECOND = UUID(int=1), UUID(int=2)


def listing(*texts: str, run: UUID = FIRST, pattern: str = "fibrosis") -> Listing:
    return Listing(run, ("case", 0), texts, (pattern,), ranked=True)


@pytest.mark.parametrize(
    ("values", "decide"),
    [
        ([], []),
        ([[0.0], [0.5]], []),
        ([[0.0, 1.0]], [0]),
        ([[1.0], [0.0, 0.5]], []),
        ([[0.0, 1.0], [0.5], [0.0, 0.3]], [0]),
    ],
)
def test_a_text_decides_when_it_may_be_worth_more_than_the_rest(
    values: list[list[float]], decide: list[int]
) -> None:
    assert deciding(values) == decide


def test_a_known_text_isn_t_asked_about(terminology: Terminology) -> None:
    found = counted(
        terminology, [listing("Glimmer fibrosis", "Glimmer fever", "GLIMMER FEVER")]
    )
    assert (found.texts, found.distinct, found.known) == (2, 2, 2)
    assert {t.queued for t in found.by_metric.values()} == {0}
    assert (found.patterns, found.guessed) == (1, 1)


def test_a_text_of_several_concepts_is_asked_about_when_it_decides(
    terminology: Terminology,
) -> None:
    alone = counted(terminology, [listing("GF")])
    assert (alone.known, alone.ambiguous) == (0, 1)
    assert alone.by_metric["naming the diagnosis"].queued == 1
    decided = counted(terminology, [listing("Glimmer fibrosis", "GF")])
    assert decided.by_metric["naming the diagnosis"].queued == 0
    assert decided.by_metric["naming the diagnosis"].assumed == 1


def test_a_text_is_asked_about_once_and_told_when_it_was_first_seen(
    terminology: Terminology,
) -> None:
    found = counted(
        terminology,
        [
            listing("glimmer fibrosiss"),
            listing("Glimmer fibrosiss", "fibrosis of glimmer lung", run=SECOND),
        ],
    )
    assert (found.texts, found.distinct, found.late) == (3, 2, 1)
    tally = found.by_metric["naming the diagnosis"]
    assert (tally.queued, tally.seen, tally.late) == (2, 3, 1)


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_the_command_counts_what_the_stored_answers_list(
    conn: Connection,
    db: str,
    terminology: Terminology,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert stored(Store(conn)).lined > 0
    held = stored(Store(conn), lines=True)
    texts = {text for listing in held.listings for text in listing.texts}
    assert "Pneumonia" in texts
    path = tmp_path / "fake.terminology"
    terminology.write(path)
    monkeypatch.setenv("DB_NAME", db)
    monkeypatch.setattr(sys, "argv", ["chatddx", "count-lookups", str(path), "--lines"])
    main()
    said = capsys.readouterr().out
    assert f"{held.runs} runs with a score" in said
    assert not any(text in said for text in texts)


def test_the_command_says_when_there_is_nothing_to_count(
    conn: Connection,
    db: str,
    terminology: Terminology,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert stored(Store(conn)).listings == ()
    path = tmp_path / "fake.terminology"
    terminology.write(path)
    monkeypatch.setenv("DB_NAME", db)
    monkeypatch.setattr(sys, "argv", ["chatddx", "count-lookups", str(path)])
    with pytest.raises(SystemExit, match="no answer lists a diagnosis"):
        main()

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import JsonValue

from chatddx.cli import main
from chatddx.fake_vllm.script import Script, Turn
from chatddx.inventory import World
from chatddx.runner import Refused
from chatddx.store.store import Connection, Store
from chatddx.terminologies import Terminology
from chatddx.terminologies.asking import Failing, asking, cleared
from chatddx.terminologies.coding import Ask, picked, rewritten, shortlist
from chatddx.terminologies.counting import Listing, stored
from chatddx.terminologies.likeness import Likeness
from chatddx.terminologies.trial import (
    ALIKE,
    Coder,
    Hidden,
    Key,
    agreement,
    hidden,
    keyed,
    texts,
)
from chatddx.test.world import GPT_OSS, QWEN, faked, freed, world_facts

RUN = UUID(int=1)


def listing(*named: str, pattern: str = "fibrosis") -> Listing:
    return Listing(RUN, ("case", 0), named, (pattern,), ranked=True)


def says(answer: JsonValue) -> Ask:
    return lambda _prompt, _schema: answer


def picks(wanted: str, rewrite: str = "") -> Ask:
    """A model that picks the option of the name, and none where it isn't one."""

    def ask(prompt: str, schema: dict[str, JsonValue]) -> JsonValue:
        if "names" in json.dumps(schema):
            return {"names": [rewrite] if rewrite else []}
        option = re.search(rf'^(\d+)\. "{wanted}"', prompt, re.MULTILINE)
        return {"picks": [option[1] if option else "none"]}

    return ask


def told(_done: Mapping[str, int], _of: int) -> None:
    pass


def concept(terminology: Terminology, text: str) -> str:
    (found,) = terminology.named(text)
    return found


def test_a_pick_is_a_concept_on_the_list_or_none_of_them(
    terminology: Terminology,
) -> None:
    fibrosis = concept(terminology, "Glimmer fibrosis")
    fever = concept(terminology, "Glimmer fever")
    name = terminology.name(fibrosis)

    def pick(ask: Ask) -> frozenset[str] | None:
        return picked(ask, terminology, "GF", (fibrosis, fever), "one")

    assert pick(picks(name)) == {fibrosis}
    assert pick(picks("Malaria")) == frozenset()
    assert pick(says({"picks": ["1", "2"]})) == {fibrosis, fever}
    unread: list[JsonValue] = [None, {"picks": ["3"]}, {"picks": []}, {"picks": "1"}]
    assert [pick(says(a)) for a in unread] == [None] * 4
    assert picked(picks(name), terminology, "GF", (), "one") == frozenset()


def test_a_model_is_given_the_text_and_no_likeness(terminology: Terminology) -> None:
    asked: list[str] = []

    def ask(prompt: str, _schema: dict[str, JsonValue]) -> JsonValue:
        asked.append(prompt)
        return {"names": ["Glimmer fibrosis"]}

    assert rewritten(ask, "GF, likely") == ("Glimmer fibrosis",)
    likeness = Likeness(terminology)
    among = shortlist(likeness, ["GF, likely", "Glimmer fibrosis"])
    assert concept(terminology, "Glimmer fibrosis") in among
    _ = picked(ask, terminology, "GF, likely", among, "one")
    assert all("GF, likely" in prompt for prompt in asked)
    assert not any("0." in prompt for prompt in asked)


def test_a_synonym_is_hidden_with_what_holds_its_words(
    terminology: Terminology,
) -> None:
    fibrosis = terminology.named("Glimmer fibrosis")
    synonyms, without = hidden(terminology, [fibrosis], 50)
    assert synonyms
    assert len({s.concept for s in synonyms}) == len(synonyms)
    for synonym in synonyms:
        assert terminology.named(synonym.text) == {synonym.concept}
        assert synonym.concept not in without.named(synonym.text)
        assert without.name(synonym.concept) == terminology.name(synonym.concept)
    assert hidden(terminology, [fibrosis], 50)[0] == synonyms


def test_the_key_tells_how_often_coders_are_right_and_right_together(
    terminology: Terminology,
) -> None:
    fibrosis = concept(terminology, "Glimmer fibrosis")
    name = terminology.name(fibrosis)
    synonyms = (Hidden("stiff glimmer", fibrosis), Hidden("fever", fibrosis))
    coders = (
        Coder("one", picks(name, rewrite=name)),
        Coder("other", says(None), capacity=2),
    )
    found = keyed(coders, terminology, synonyms, [], Likeness(terminology), told)
    assert (found.listed, found.right, found.unread) == (2, {"one": 2}, {"other": 2})
    assert found.agreed == 0
    both = (coders[0], Coder("other", picks(name)))
    found = keyed(both, terminology, synonyms, [], Likeness(terminology), told)
    assert (found.agreed, found.agreed_right, found.mistaken) == (2, 2, ())


def test_a_mistake_both_make_is_told_and_what_it_does_to_a_target(
    terminology: Terminology,
) -> None:
    fibrosis = concept(terminology, "Glimmer fibrosis")
    fever = concept(terminology, "Glimmer fever")
    name, other = terminology.name(fibrosis), terminology.name(fever)
    both = (Coder("one", picks(other, other)), Coder("other", picks(other)))

    def found(target: str) -> Key:
        return keyed(
            both,
            terminology,
            [Hidden("fibrosis of glimmer", fibrosis)],
            [frozenset((target,))],
            Likeness(terminology),
            told,
        )

    missed, credited = found(fibrosis), found(fever)
    assert missed.mistaken == (("fibrosis of glimmer", name, (other,)),)
    assert (missed.credited, missed.missed) == (0, 1)
    assert (credited.credited, credited.missed) == (1, 0)


def test_a_synonym_off_the_shortlist_is_told(terminology: Terminology) -> None:
    fibrosis = concept(terminology, "Glimmer fibrosis")
    both = (Coder("one", says({"names": []})), Coder("other", says({"names": []})))
    found = keyed(
        both,
        terminology,
        [Hidden("zzz", fibrosis)],
        [],
        Likeness(terminology),
        told,
    )
    assert found.unlisted == (("zzz", terminology.name(fibrosis), ()),)
    assert found.listed == 0


def test_coders_that_pick_apart_decide_where_one_names_the_target(
    terminology: Terminology,
) -> None:
    fibrosis = terminology.name(concept(terminology, "Glimmer fibrosis"))
    fever = terminology.name(concept(terminology, "Glimmer fever"))
    listings = [listing("glimmer fibrosiss or feverr", "Glimmer fever")]
    unknown = texts(terminology, listings)
    assert list(unknown.values()) == ["glimmer fibrosiss or feverr"]

    def agreed(one: Ask, other: Ask) -> tuple[int, int, int]:
        coders = (Coder("one", one), Coder("other", other))
        found = agreement(
            coders, terminology, unknown, listings, 9, Likeness(terminology), told
        )
        assert found.drawn == found.unknown == 1
        assert found.by_pattern == 0
        return found.by_concept, found.one, found.deciding

    assert agreed(picks(fibrosis, fibrosis), picks(fibrosis)) == (1, 0, 0)
    assert agreed(picks(fibrosis, fibrosis), picks("Malaria")) == (0, 1, 1)
    assert agreed(picks(fever, fever), picks("Malaria")) == (0, 1, 0)


def test_a_person_is_dealt_what_is_disputed_and_some_of_the_rest(
    terminology: Terminology,
) -> None:
    fibrosis = terminology.name(concept(terminology, "Glimmer fibrosis"))
    rest = [f"fibrosis nr {n}" for n in range(ALIKE)]
    listings = [listing("glimmer fibrosiss", *rest)]
    both = (Coder("one", picks(fibrosis, fibrosis)), Coder("other", picks(fibrosis)))
    found = agreement(
        both,
        terminology,
        texts(terminology, listings),
        listings,
        99,
        Likeness(terminology),
        told,
    )
    (disputed,) = (c for c in found.cards if c.disputed)
    assert disputed.text == "glimmer fibrosiss"
    assert (disputed.found, disputed.named) == (False, (True, True))
    assert disputed.picked == ((fibrosis,), (fibrosis,))
    assert len(found.cards) == 1 + ALIKE // 2


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_a_text_is_sent_only_where_every_endpoint_is_cleared(
    conn: Connection, tmp_path: Path
) -> None:
    store = Store(conn)
    world = World.load(freed(tmp_path)).inventory
    listings = stored(store, lines=True).listings
    assert listings
    assert cleared(world, store.get, [QWEN, GPT_OSS], listings) == listings
    some = {**world.cleared, GPT_OSS: ("typed",)}
    barred = world.model_copy(update={"cleared": some})
    assert cleared(barred, store.get, [QWEN, GPT_OSS], listings) == ()
    assert cleared(barred, store.get, [QWEN], listings) == listings
    with pytest.raises(Refused, match="no source"):
        _ = cleared(
            world.model_copy(update={"sources": {}}), store.get, [QWEN], listings
        )


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_an_endpoint_that_keeps_failing_is_asked_no_more(
    conn: Connection, tmp_path: Path
) -> None:
    store = Store(conn)
    world = World.load(freed(tmp_path)).inventory
    script = Script([Turn(content="{"), *[Turn(status=400)] * 10])
    with faked(world, store.get, script=script):
        ask = asking(world, store.get, world_facts(), QWEN, "off")
        assert [ask("?", {"type": "object"}) for _ in range(10)] == [None] * 10
        with pytest.raises(Failing, match="10 questions in a row.*HTTP 400"):
            _ = ask("?", {"type": "object"})
    with pytest.raises(Refused, match="can't be confirmed"):
        _ = asking(world, store.get, world_facts(), QWEN, "off")


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_the_command_tries_two_endpoints_and_prints_counts_alone(
    conn: Connection,
    db: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = Store(conn)
    path = freed(tmp_path)
    world = World.load(path).inventory
    monkeypatch.setenv("DB_NAME", db)
    asked = ["try-coding", QWEN, GPT_OSS, "--world", str(path), "--synonyms", "3"]
    monkeypatch.setattr(sys, "argv", ["chatddx", *asked])
    with faked(world, store.get, QWEN), faked(world, store.get, GPT_OSS):
        main()
    said = capsys.readouterr().out
    assert "[key] 3 synonyms hidden" in said
    assert "don't read" in said
    written = {t for held in stored(store).listings for t in held.texts}
    assert not any(text in said for text in written)


@pytest.mark.parametrize("template", ["ran"], indirect=True)
def test_the_check_asks_a_person_and_ends_in_counts(
    conn: Connection,
    db: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store = Store(conn)
    path = freed(tmp_path)
    world = World.load(path).inventory
    monkeypatch.setenv("DB_NAME", db)
    asked = ["try-coding", QWEN, GPT_OSS, "--world", str(path), "--synonyms", "0"]
    monkeypatch.setattr(sys, "argv", ["chatddx", *asked, "--check"])
    with pytest.raises(SystemExit, match="at a terminal"):
        main()

    questions: list[str] = []

    def says(question: str) -> str:
        questions.append(question)
        return "?" if len(questions) == 1 else "y" if "y/n" in questions[-1] else "u"

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", says)
    with faked(world, store.get, QWEN), faked(world, store.get, GPT_OSS):
        main()
    said = capsys.readouterr().out
    assert "[key]" not in said
    shown, counts = said.split("counts alone, to paste:")
    assert "0 synonyms" not in shown
    assert "judged" in counts
    written = {t for held in stored(store).listings for t in held.texts}
    assert any(text in question for text in written for question in questions)
    assert not any(text in counts for text in written)

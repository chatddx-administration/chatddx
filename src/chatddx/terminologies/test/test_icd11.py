import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from chatddx.cli import main
from chatddx.terminologies import BUNDLED, Term, Terminology, fake_icd11, icd11
from chatddx.terminologies.fake_snomed import Fake

SHIPPED = "sha256:1f9edbbd02375a0f0086dcb3b6a6aebd1a2ec0f9c3d650d704ac19d3f3e40a8e"


@pytest.fixture
def api() -> Iterator[str]:
    with fake_icd11.served() as url:
        yield url


def test_it_reads_the_foundation(api: str) -> None:
    read = icd11.read(api, ["en", "sv"])
    assert (read.source, read.edition, read.release, read.uri + "111") == (
        "icd11",
        "foundation",
        fake_icd11.RELEASE,
        "http://id.who.int/icd/entity/111",
    )
    assert read.concepts == {
        "": (),
        "1": ("",),
        "2": ("",),
        "11": ("1",),
        "12": ("1",),
        "111": ("11", "12"),
    }
    assert {t for t in read.terms if t.concept == "111"} == {
        Term("111", "", "code", "FA02.1"),
        Term("111", "en", "preferred", "Glimmer lung fever"),
        Term("111", "sv", "preferred", "Glimmerlungfeber"),
        Term("111", "sv", "accepted", "Lamplunga"),
    }
    assert {t.concept for t in read.terms if t.use == "code"} == {"11", "12", "111"}
    assert read.named("gf") == {"11", "12"}
    assert read.named("FA02.1") == frozenset()
    assert read.ancestors("111") == {"111", "11", "12", "1", ""}


def test_it_reads_the_kinds_of_an_entity(api: str) -> None:
    read = icd11.read(api, ["sv"], root="12")
    assert read.concepts == {"12": (), "111": ("12",)}


def test_it_leaves_out_what_is_a_kind_of_nothing_else(api: str) -> None:
    read = icd11.read(api, ["sv"], without=["2", "11"])
    assert read.concepts == {"": (), "1": ("",), "12": ("1",), "111": ("12",)}
    with pytest.raises(ValueError, match="nothing is of the kind 3 to leave out"):
        _ = icd11.read(api, ["sv"], without=["3"])


def test_a_kept_foundation_loads_as_it_was(api: str, tmp_path: Path) -> None:
    read = icd11.read(api, ["en", "sv"])
    read.write(tmp_path / "kept")
    loaded = Terminology.load(tmp_path / "kept", read.digest)
    assert (loaded.root, loaded.concepts) == ("", read.concepts)
    assert set(loaded.terms) == set(read.terms)
    assert "CC BY-ND 3.0 IGO" in loaded.notice


def test_it_refuses_another_language_or_release_than_asked_for(api: str) -> None:
    with pytest.raises(ValueError, match="answers in en when asked for de"):
        _ = icd11.read(api, ["en", "de"])
    with pytest.raises(ValueError, match="releaseId=2025-01 isn't found"):
        _ = icd11.read(api, ["en"], release="2025-01")
    with pytest.raises(ValueError, match="entity/3.* isn't found"):
        _ = icd11.read(api, ["en"], root="3")


def test_it_refuses_an_address_it_can_t_read() -> None:
    with pytest.raises(ValueError, match="isn't an http:// address"):
        _ = icd11.read("localhost:8382", ["en"])


@pytest.mark.parametrize(
    ("term", "read"),
    [
        ("glimmer fever", set[str]()),
        ("glimmer fever NOS", {"glimmer fever"}),
        ("glimmerfeber, ospecificerad", {"glimmerfeber"}),
        ("GF - [glimmer fever]", {"GF", "glimmer fever"}),
        ("GF 1 – [glimmer fever 1] NOS", {"GF 1", "glimmer fever 1"}),
        ("GF [glimmerfeber] i lampan", {"GF i lampan", "glimmerfeber i lampan"}),
        ("sequel of GF - [glimmer fever]", {"sequel of GF"}),
    ],
)
def test_a_term_is_read_as_it_is_written_outside_icd_11(
    term: str, read: set[str]
) -> None:
    assert icd11.derived(term) == read


def test_a_term_not_translated_is_told_to_be_in_english(api: str) -> None:
    read = icd11.read(api, ["sv"])
    assert {t for t in read.terms if t.concept == "2"} == {
        Term("2", "en", "preferred", "Lamp use")
    }


def test_a_term_not_translated_is_kept_in_the_language_it_is_in() -> None:
    foundation = [
        Fake("", (), {"en": ("Fake",), "sv": ("Påhittad",)}),
        Fake("1", ("",), {"en": ("Glimmer",)}),
    ]
    with fake_icd11.served(foundation) as url:
        read = icd11.read(url, ["sv"])
    assert Term("1", "en", "preferred", "Glimmer") in read.terms


def test_the_command_writes_the_foundation(
    api: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "icd11.terminology"
    given = ["chatddx", "import-icd11", api, "--language", "sv", "--to", str(path)]
    monkeypatch.setattr(sys, "argv", given)
    main()
    assert Terminology.load(path).digest in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*given, "--release", "1"])
    with pytest.raises(SystemExit, match="import-icd11: .* isn't found"):
        main()


def test_the_release_chatddx_ships_with_is_as_the_importer_writes_it() -> None:
    held = Terminology.load(BUNDLED, SHIPPED)
    assert BUNDLED.name == f"{held.source}-{held.release}.terminology.xz"
    assert held.notice == icd11.NOTICE
    assert {t for t in held.terms if t.use == "derived"} == {
        t._replace(use="derived", text=text)
        for t in held.terms
        if t.use in ("preferred", "accepted")
        for text in icd11.derived(t.text)
    }

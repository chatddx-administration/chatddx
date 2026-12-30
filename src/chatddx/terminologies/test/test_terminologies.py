import sys
from pathlib import Path

import pytest

from chatddx.cli import main
from chatddx.terminologies import Term, Terminology, fake_snomed, normalized, snomed
from chatddx.terminologies.fake_snomed import Fake


@pytest.fixture
def packages(tmp_path: Path) -> tuple[Path, Path]:
    return fake_snomed.write(tmp_path)


def test_it_reads_the_findings_of_an_edition_and_its_extension(
    packages: tuple[Path, Path],
) -> None:
    read = snomed.read(packages)
    assert (read.source, read.edition, read.release) == (
        "snomed",
        "SE1000052",
        fake_snomed.SWEDISH_RELEASE,
    )
    assert read.notice.endswith("Made of INT 20260831, SE1000052 20261130.")
    assert read.concepts == {
        snomed.CLINICAL_FINDING: (),
        "fake-fever": (snomed.CLINICAL_FINDING,),
        "fake-lung": (snomed.CLINICAL_FINDING,),
        "fake-lung-fever": ("fake-fever", "fake-lung"),
        "fake-fibrosis": ("fake-lung",),
        "fake-winter-fever": ("fake-fever",),
    }
    assert {t for t in read.terms if t.concept == "fake-lung-fever"} == {
        Term("fake-lung-fever", "en", "name", "Glimmer lung fever (fake)"),
        Term("fake-lung-fever", "en", "preferred", "Glimmer lung fever"),
        Term("fake-lung-fever", "en", "accepted", 'So-called "lamp lung"'),
        Term("fake-lung-fever", "sv", "name", "Glimmerlungfeber (fake)"),
        Term("fake-lung-fever", "sv", "preferred", "Glimmerlungfeber"),
        Term("fake-lung-fever", "sv", "accepted", "Lamplunga"),
    }


def test_it_reads_only_the_languages_asked_for(packages: tuple[Path, Path]) -> None:
    read = snomed.read(packages, languages=["sv"])
    assert {t.language for t in read.terms} == {"sv"}


def test_an_extension_changes_what_the_edition_says(
    packages: tuple[Path, Path], tmp_path: Path
) -> None:
    changed = tmp_path / "changed.zip"
    retired = Fake(
        "fake-fibrosis", ("fake-lung",), {"en": ("Glimmer fibrosis",)}, active=False
    )
    fake_snomed.package(changed, [retired], "XX", "20261231")
    for given in ([packages[0], changed], [changed, packages[0]]):
        assert "fake-fibrosis" not in snomed.read(given).concepts


def test_it_refuses_what_isn_t_a_whole_release(
    packages: tuple[Path, Path], tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="give the edition an extension depends on"):
        _ = snomed.read(packages[1:])
    with pytest.raises(ValueError, match="no active concept 1 to start from"):
        _ = snomed.read(packages, root="1")
    empty = tmp_path / "empty.zip"
    _ = empty.write_bytes(b"PK\x05\x06" + bytes(18))
    with pytest.raises(ValueError, match="holds no snapshot"):
        _ = snomed.read([empty])


def test_a_term_is_looked_up_by_its_words(packages: tuple[Path, Path]) -> None:
    read = snomed.read(packages)
    assert normalized("  Glimmer-LUNG\nfever. ") == "glimmer lung fever"
    assert read.named("glimmer-lung fever") == {"fake-lung-fever"}
    assert normalized("Haemorrhage, tumours") == normalized("hemorrhage tumors")
    assert read.named("GLIMMERFEBER") == {"fake-fever"}
    assert read.named("GF") == {"fake-fever", "fake-fibrosis"}
    for missing in ("Glimmer ague", "Glimmer lamp", "Glimmer fever (fake)", "", "?"):
        assert read.named(missing) == frozenset()


def test_ancestors_go_by_every_parent(packages: tuple[Path, Path]) -> None:
    assert snomed.read(packages).ancestors("fake-lung-fever") == {
        "fake-lung-fever",
        "fake-fever",
        "fake-lung",
        snomed.CLINICAL_FINDING,
    }


def test_a_release_is_kept_the_same_whatever_order_it_is_read_in(
    packages: tuple[Path, Path], tmp_path: Path
) -> None:
    read = snomed.read(packages)
    backwards = Terminology(
        read.source,
        read.edition,
        read.release,
        read.uri,
        read.notice,
        read.root,
        {c: read.concepts[c][::-1] for c in reversed(read.concepts)},
        read.terms[::-1],
    )
    assert backwards.digest == read.digest
    path = tmp_path / "kept.terminology"
    read.write(path)
    loaded = Terminology.load(path, read.digest)
    assert loaded.digest == read.digest
    assert loaded.concepts == read.concepts
    with pytest.raises(ValueError, match="not sha256:0"):
        _ = Terminology.load(path, "sha256:0")
    packed = tmp_path / "kept.terminology.xz"
    read.write(packed)
    assert packed.stat().st_size < path.stat().st_size
    assert Terminology.load(packed, read.digest).concepts == read.concepts
    _ = packed.write_bytes(b"plain")
    with pytest.raises(ValueError, match="doesn't decompress"):
        _ = Terminology.load(packed)
    _ = path.write_text("{}\n")
    with pytest.raises(ValueError, match="isn't a chatddx.terminology/1 file"):
        _ = Terminology.load(path)


def test_the_command_writes_a_release(
    packages: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "snomed.terminology"
    given = ["chatddx", "import-snomed", *map(str, packages), "--to", str(path)]
    monkeypatch.setattr(sys, "argv", given)
    main()
    written = Terminology.load(path)
    assert written.digest in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*given[:2], str(path), "--to", str(path)])
    with pytest.raises(SystemExit, match="import-snomed: "):
        main()

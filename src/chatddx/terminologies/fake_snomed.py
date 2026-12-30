"""A SNOMED CT release of made-up concepts, in the format of a real one, for where there
is no licence. No concept, term or code of theirs is in it but the format's own."""

import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .snomed import (
    CLINICAL_FINDING,
    CONCEPTS,
    DESCRIPTIONS,
    FULLY_SPECIFIED_NAME,
    INFERRED,
    IS_A,
    LANGUAGES,
    RELATIONSHIPS,
    SYNONYM,
)

ROOT = "fake-root"
RELEASE = "20260831"
SWEDISH_RELEASE = "20261130"
_PREFERRED = "900000000000548007"
_ACCEPTED = "900000000000549004"


@dataclass(frozen=True)
class Fake:
    """A concept as a release writes it: each language's terms, the preferred first."""

    code: str
    parents: tuple[str, ...]
    terms: dict[str, tuple[str, ...]] = field(
        default_factory=dict[str, tuple[str, ...]]
    )
    active: bool = True


# Scope: what is awkward in a real release: a concept with two parents, a term of two
# concepts, a retired concept, one outside the clinical findings, and a quote in a term.
EDITION = (
    Fake(ROOT, (), {"en": ("Fake concept",)}),
    Fake(CLINICAL_FINDING, (ROOT,), {"en": ("Finding",)}),
    Fake("fake-tool", (ROOT,), {"en": ("Glimmer lamp",)}),
    Fake("fake-fever", (CLINICAL_FINDING,), {"en": ("Glimmer fever", "GF")}),
    Fake("fake-lung", (CLINICAL_FINDING,), {"en": ("Disorder of the glimmer lung",)}),
    Fake(
        "fake-lung-fever",
        ("fake-fever", "fake-lung"),
        {"en": ("Glimmer lung fever", 'So-called "lamp lung"')},
    ),
    Fake("fake-fibrosis", ("fake-lung",), {"en": ("Glimmer fibrosis", "GF")}),
    Fake("fake-ague", ("fake-fever",), {"en": ("Glimmer ague",)}, active=False),
)
SWEDISH = {
    "fake-fever": ("Glimmerfeber",),
    "fake-lung-fever": ("Glimmerlungfeber", "Lamplunga"),
}
SWEDISH_ONLY = (
    Fake("fake-winter-fever", ("fake-fever",), {"sv": ("Vinterglimmerfeber",)}),
)


def write(directory: Path) -> tuple[Path, Path]:
    """The edition and the Swedish extension that depends on it, each a zip."""
    edition = directory / "fake-edition.zip"
    extension = directory / "fake-extension.zip"
    package(edition, EDITION, "INT", RELEASE)
    package(extension, SWEDISH_ONLY, "SE1000052", SWEDISH_RELEASE, SWEDISH)
    return edition, extension


def package(
    path: Path,
    concepts: Sequence[Fake],
    edition: str,
    release: str,
    translated: dict[str, tuple[str, ...]] | None = None,
) -> None:
    described: list[tuple[str, str, str, tuple[str, ...]]] = [
        (c.code, language, "1" if c.active else "0", terms)
        for c in concepts
        for language, terms in c.terms.items()
    ]
    described += [(c, "sv", "1", terms) for c, terms in (translated or {}).items()]
    by_language: dict[str, list[tuple[str, ...]]] = {}
    accepted: dict[str, list[tuple[str, ...]]] = {}
    for code, language, active, terms in described:
        written = [(FULLY_SPECIFIED_NAME, f"{terms[0]} (fake)", _PREFERRED)]
        written += [
            (SYNONYM, t, _ACCEPTED if n else _PREFERRED) for n, t in enumerate(terms)
        ]
        for n, (kind, term, use) in enumerate(written):
            id = f"{code}-{language}-{n}"
            by_language.setdefault(language, []).append(
                (id, release, active, "", code, language, kind, term, "")
            )
            accepted.setdefault(language, []).append(
                (f"{id}-use", release, active, "", language, id, use)
            )
    files = {
        "Concept_Snapshot": (
            CONCEPTS,
            [(c.code, release, "1" if c.active else "0", "", "") for c in concepts],
        ),
        "Relationship_Snapshot": (
            RELATIONSHIPS,
            [
                (f"{c.code}-{p}", release, "1" if c.active else "0", "")
                + (c.code, p, "0", IS_A, INFERRED, "")
                for c in concepts
                for p in c.parents
            ],
        ),
    }
    files |= {
        f"Description_Snapshot-{language}": (DESCRIPTIONS, rows)
        for language, rows in by_language.items()
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (columns, rows) in files.items():
            z.writestr(
                f"Fake/Snapshot/Terminology/sct2_{name}_{edition}_{release}.txt",
                _text(columns, rows),
            )
        for language, rows in accepted.items():
            z.writestr(
                "Fake/Snapshot/Refset/Language/der2_cRefset_LanguageSnapshot-"
                + f"{language}_{edition}_{release}.txt",
                _text(LANGUAGES, rows),
            )


def _text(columns: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    return "".join("\t".join(row) + "\r\n" for row in (columns, *rows))

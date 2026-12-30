import re
import zipfile
from collections.abc import Collection, Iterator, Sequence
from io import TextIOWrapper
from pathlib import Path, PurePosixPath

from .terminology import Term, Terminology, Use

# Dependency: SNOMED CT's Release Format 2, as its Release File Specification has it
# (https://docs.snomed.org/snomed-ct-specifications/snomed-ct-release-file-specification).
CLINICAL_FINDING = "404684003"
IS_A = "116680003"
INFERRED = "900000000000011006"
FULLY_SPECIFIED_NAME = "900000000000003001"
SYNONYM = "900000000000013009"
_USED: dict[str, Use] = {
    "900000000000548007": "preferred",
    "900000000000549004": "accepted",
}

CONCEPTS = ("id", "effectiveTime", "active", "moduleId", "definitionStatusId")
DESCRIPTIONS = (
    "id",
    "effectiveTime",
    "active",
    "moduleId",
    "conceptId",
    "languageCode",
    "typeId",
    "term",
    "caseSignificanceId",
)
RELATIONSHIPS = (
    "id",
    "effectiveTime",
    "active",
    "moduleId",
    "sourceId",
    "destinationId",
    "relationshipGroup",
    "typeId",
    "characteristicTypeId",
    "modifierId",
)
LANGUAGES = (
    "id",
    "effectiveTime",
    "active",
    "moduleId",
    "refsetId",
    "referencedComponentId",
    "acceptabilityId",
)

_CONCEPT_FILE = re.compile(r"x?sct2_Concept_Snapshot_([^_]+)_(\d{8})\.txt")
_DESCRIPTION_FILE = re.compile(r"x?sct2_Description_Snapshot(-[^_]+)?_.*\.txt")
_RELATIONSHIP_FILE = re.compile(r"x?sct2_Relationship_Snapshot_.*\.txt")
_LANGUAGE_FILE = re.compile(r"x?der2_cRefset_[^_]*LanguageSnapshot(-[^_]+)?_.*\.txt")

NOTICE = (
    "This material includes SNOMED Clinical Terms® (SNOMED CT®) which is used by "
    + "permission of the International Health Terminology Standards Development "
    + "Organisation (IHTSDO). All rights reserved. SNOMED CT®, was originally created by "
    + "The College of American Pathologists. “SNOMED” and “SNOMED CT” are registered trade "
    + "marks of the IHTSDO."
)

type _Row = tuple[str, ...]


def read(
    packages: Sequence[Path],
    root: str = CLINICAL_FINDING,
    languages: Collection[str] = (),
) -> Terminology:
    """The root and what is a kind of it, in the release the packages make up together,
    with its terms in the languages, or in all of them. It is named after the last
    package, an extension given after the edition it depends on. Reads every row of each
    package's snapshot. Raises a ValueError when the packages don't hold a whole
    release."""
    zips = [zipfile.ZipFile(p) for p in packages]
    try:
        named = [_named(z) for z in zips]
        edition, release = named[-1]
        concepts = {r[0] for r in _latest(zips, _CONCEPT_FILE, CONCEPTS)}
        parents: dict[str, set[str]] = {}
        for row in _latest(zips, _RELATIONSHIP_FILE, RELATIONSHIPS):
            if row[7] == IS_A and row[8] == INFERRED:
                parents.setdefault(row[4], set()).add(row[5])
        kept = _below(root, concepts, parents)
        used: dict[str, Use] = {}
        for row in _latest(zips, _LANGUAGE_FILE, LANGUAGES):
            if (use := _USED.get(row[6])) and used.get(row[5]) != "preferred":
                used[row[5]] = use
        terms = [
            Term(row[4], row[5], use, " ".join(row[7].split()))
            for row in _latest(zips, _DESCRIPTION_FILE, DESCRIPTIONS)
            if row[4] in kept
            and (not languages or row[5] in languages)
            and (use := _use(row, used)) is not None
        ]
    finally:
        for z in zips:
            z.close()
    return Terminology(
        "snomed",
        edition,
        release,
        "http://snomed.info/id/",
        f"{NOTICE} Made of {', '.join(' '.join(n) for n in named)}.",
        root,
        {c: tuple(sorted(parents.get(c, set()) & kept)) for c in kept},
        tuple(terms),
    )


def _use(row: _Row, used: dict[str, Use]) -> Use | None:
    # Policy: a term no language reference set names isn't valid in any of them.
    if row[0] not in used:
        return None
    match row[6]:
        case t if t == FULLY_SPECIFIED_NAME:
            return "name"
        case t if t == SYNONYM:
            return used[row[0]]
        case _:
            return None


def _below(
    root: str, concepts: set[str], parents: dict[str, set[str]]
) -> frozenset[str]:
    missing = {p for c in concepts for p in parents.get(c, ()) if p not in concepts}
    if missing:
        raise ValueError(
            f"{len(missing)} parents, {min(missing)} among them, are in none of the "
            + "packages: give the edition an extension depends on before it"
        )
    if root not in concepts:
        raise ValueError(f"no active concept {root} to start from")
    children: dict[str, list[str]] = {}
    for concept in concepts:
        for parent in parents.get(concept, ()):
            children.setdefault(parent, []).append(concept)
    found = {root}
    left = [root]
    while left:
        new = set(children.get(left.pop(), ())) - found
        found |= new
        left += new
    return frozenset(found)


def _named(package: zipfile.ZipFile) -> tuple[str, str]:
    for name in package.namelist():
        if found := _CONCEPT_FILE.fullmatch(PurePosixPath(name).name):
            return found[1], found[2]
    raise ValueError(f"{package.filename} holds no snapshot of SNOMED CT's concepts")


def _latest(
    packages: Sequence[zipfile.ZipFile], file: re.Pattern[str], columns: _Row
) -> Iterator[_Row]:
    """The active rows, each as its latest package has it, since an extension may change
    or retire what is in the edition it depends on."""
    found: dict[str, _Row] = {}
    for package in packages:
        for name in package.namelist():
            if file.fullmatch(PurePosixPath(name).name):
                for row in _rows(package, name, columns):
                    held = found.get(row[0])
                    if held is None or held[1] <= row[1]:
                        found[row[0]] = row
    if not found:
        raise ValueError(f"no package holds a file such as {file.pattern}")
    return (row for row in found.values() if row[2] == "1")


# Dependency: RF2 quotes nothing, so a term may hold a quote that the csv module would
# read as its own.
def _rows(package: zipfile.ZipFile, name: str, columns: _Row) -> Iterator[_Row]:
    with TextIOWrapper(package.open(name), "utf-8-sig", newline="\r\n") as lines:
        head = tuple(next(lines, "").rstrip("\r\n").split("\t"))
        if head != columns:
            raise ValueError(f"{name} has the columns {head}, not {columns}")
        for n, line in enumerate(lines, 2):
            row = tuple(line.rstrip("\r\n").split("\t"))
            if len(row) != len(columns):
                raise ValueError(f"{name}:{n} has {len(row)} columns")
            yield row

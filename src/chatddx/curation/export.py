import json
import math
import re
import tempfile
import tomllib
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal, cast, override

from pydantic import BaseModel, ConfigDict, JsonValue

from chatddx.catalog import Subject, families, read, threads
from chatddx.factors.base import resolve
from chatddx.factors.cases import Appendix, Case, Vignette, clean
from chatddx.factors.scoring import Expectation
from chatddx.identity import Person, owns
from chatddx.store.catalog import Rows
from chatddx.store.people import People
from chatddx.store.store import Connection, Store

from .plan import load_cases
from .write import ARCHIVE, short


class _Absent:
    @override
    def __repr__(self) -> str:
        return "absent"


_ABSENT = _Absent()
type _Held = JsonValue | _Absent


@dataclass
class _Case:
    path: Path
    table: dict[str, Any]
    vignette: Vignette
    names: dict[str, str] = field(default_factory=dict[str, str])
    changed: bool = False

    def appendices(self) -> dict[str, str]:
        return cast(dict[str, str], self.table.setdefault("appendices", {}))

    def entry(self, appended: tuple[str, ...]) -> dict[str, Any] | None:
        if not appended:
            return self.table
        withs = cast(list[dict[str, Any]], self.table.get("with", []))
        return next((w for w in withs if tuple(w["appendices"]) == appended), None)


def _authored(value: _Held) -> bool:
    if not isinstance(value, list):
        return False
    authors = [i.get("author") for i in value if isinstance(i, dict)]
    return (
        len(authors) == len(value)
        and all(isinstance(a, str) for a in authors)
        and len(set(authors)) == len(authors)
    )


def _by_author(value: _Held) -> dict[str, JsonValue]:
    if isinstance(value, _Absent):
        return {}
    return {
        str(cast(dict[str, JsonValue], i)["author"]): i
        for i in cast(list[JsonValue], value)
    }


# Policy: the person's value wins where the data changed the same place since their
# fork's base; a list of what people wrote is merged an author's item at a time, as
# the portal keeps one item an author.
def merged(
    base: _Held, ours: _Held, theirs: _Held, path: str, clashes: list[str]
) -> _Held:
    if theirs == base or ours == theirs:
        return ours
    if ours == base:
        return theirs
    sides = (ours, theirs, *(() if isinstance(base, _Absent) else (base,)))
    if all(isinstance(v, dict) for v in sides):
        b, o, t = (
            {} if isinstance(v, _Absent) else cast(dict[str, JsonValue], v)
            for v in (base, ours, theirs)
        )
        kept: dict[str, JsonValue] = {}
        for key in [*o, *(k for k in t if k not in o)]:
            value = merged(
                b.get(key, _ABSENT),
                o.get(key, _ABSENT),
                t.get(key, _ABSENT),
                f"{path}/{key}",
                clashes,
            )
            if not isinstance(value, _Absent):
                kept[key] = value
        return kept
    if all(_authored(v) for v in sides):
        b, o, t = (_by_author(v) for v in (base, ours, theirs))
        items: list[JsonValue] = []
        for author in [*o, *(a for a in t if a not in o)]:
            item = merged(
                b.get(author, _ABSENT),
                o.get(author, _ABSENT),
                t.get(author, _ABSENT),
                f"{path}[{author}]",
                clashes,
            )
            if not isinstance(item, _Absent):
                items.append(item)
        return items
    clashes.append(path or "/")
    return theirs


_BARE = re.compile(r"[A-Za-z0-9_-]+")
# Policy: a case's appendices are a table under a header of their own, as the data
# sets write them.
_HEADED = {"appendices"}


def _key(key: str) -> str:
    return key if _BARE.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _string(text: str) -> str:
    if (
        "\n" in text
        and "'''" not in text
        and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text)
    ):
        return f"'''\n{text}'''"
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _value(value: Any, path: str) -> str:
    match value:
        case bool():
            return "true" if value else "false"
        case int():
            return str(value)
        case float() if math.isfinite(value):
            return repr(value)
        case str():
            return _string(value)
        case list():
            items = cast(list[Any], value)
            return (
                "["
                + ", ".join(_value(v, f"{path}/{i}") for i, v in enumerate(items))
                + "]"
            )
        case dict():
            pairs = cast(dict[str, Any], value).items()
            inner = ", ".join(
                f"{_key(k)} = {_value(v, f'{path}/{k}')}" for k, v in pairs
            )
            return "{ " + inner + " }" if inner else "{}"
        case _:
            raise ValueError(f"TOML has no {value!r}, at {path or '/'}")


def _tables(value: Any) -> bool:
    if not isinstance(value, list):
        return False
    items = cast(list[Any], value)
    return bool(items) and all(isinstance(v, dict) for v in items)


def _table(path: list[str], table: dict[str, Any], array: bool) -> list[str]:
    dotted = ".".join(_key(k) for k in path)
    lines = [f"[[{dotted}]]" if array else f"[{dotted}]"]
    later: list[tuple[list[str], Any]] = []

    def walk(prefix: list[str], held: dict[str, Any]) -> None:
        for key, value in held.items():
            keys = [*prefix, key]
            headed = not prefix and key in _HEADED and isinstance(value, dict)
            if _tables(value) or headed:
                later.append((keys, cast(Any, value)))
            elif isinstance(value, dict) and value:
                walk(keys, cast(dict[str, Any], value))
            else:
                name = ".".join(_key(k) for k in keys)
                lines.append(f"{name} = {_value(value, '/' + '/'.join(keys))}")

    walk([], table)
    for keys, value in later:
        lines.append("")
        if isinstance(value, dict):
            lines += _table([*path, *keys], cast(dict[str, Any], value), False)
        else:
            for i, item in enumerate(cast(list[dict[str, Any]], value)):
                lines += ([""] if i else []) + _table([*path, *keys], item, True)
    return lines


def _lines(text: str) -> Iterator[tuple[int, str, bool]]:
    inside: str | None = None
    for n, line in enumerate(text.split("\n")):
        yield n, line, inside is None
        i = 0
        while i < len(line):
            if inside is not None:
                if inside == '"""' and line[i] == "\\":
                    i += 2
                    continue
                if line.startswith(inside, i):
                    i += 3
                    while i < len(line) and line[i] == inside[0]:
                        i += 1
                    inside = None
                    continue
                i += 1
                continue
            char = line[i]
            if char == "#":
                break
            if line.startswith('"""', i) or line.startswith("'''", i):
                inside, i = line[i : i + 3], i + 3
                continue
            if char in "\"'":
                i += 1
                while i < len(line) and line[i] != char:
                    i += 2 if char == '"' and line[i] == "\\" else 1
            i += 1


def _case_of(header: str) -> str | None:
    try:
        cases: Any = tomllib.loads(header).get("case")
    except tomllib.TOMLDecodeError:
        return None
    ids = list(cast(dict[str, Any], cases)) if isinstance(cases, dict) else []
    return ids[0] if len(ids) == 1 else None


def rewritten(text: str, id: str, table: dict[str, Any]) -> tuple[str, bool]:
    lines = text.split("\n")
    spans: list[tuple[int, str | None]] = [
        (n, _case_of(line.strip()))
        for n, line, outside in _lines(text)
        if outside and line.lstrip().startswith("[")
    ]
    ours = [i for i, (_, held) in enumerate(spans) if held == id]
    if not ours or ours != list(range(ours[0], ours[-1] + 1)):
        raise ValueError(f"case.{id}'s tables aren't together")
    start = spans[ours[0]][0]
    end = spans[ours[-1] + 1][0] if ours[-1] + 1 < len(spans) else len(lines)
    while end > start and (
        not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")
    ):
        end -= 1
    commented = any(l.lstrip().startswith("#") for l in lines[start:end])
    written = _table(["case", id], table, False)
    return "\n".join([*lines[:start], *written, *lines[end:]]), commented


FORMAT = 1


class _Model(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class Held(_Model):
    thread: int
    digest: str
    case: str
    appendices: tuple[str, ...]
    forked: bool
    base: JsonValue = None
    data: JsonValue


class Appended(_Model):
    thread: int
    case: str
    name: str
    text: str


class Holding(_Model):
    """What a person holds of the archive's cases, as an export reads it from the
    store and merges it into a data set: each of their expectations by the archive
    case's id with the appendices its case sends, by digest, its fork's base if any;
    their appendices by digest; their cases with appendices; and what was left out.
    `chatddx export-data --json` prints it and `--from` reads it, so that it can be
    read where the store is and merged where the data set is."""

    version: Literal[1] = FORMAT
    login: str
    vignettes: dict[str, Vignette]
    appendices: dict[str, Appended]
    expectations: tuple[Held, ...]
    cases: tuple[tuple[str, tuple[str, ...]], ...]
    said: tuple[str, ...]


def _heads(rows: Rows, kind: str, of: int) -> dict[int, str]:
    ids = {t.id for t in rows.threads(kind)}
    subjects = [s for s in rows.involving(of) if s.thread in ids]
    known = read.abouts(rows, subjects)
    return {
        s.thread: threads.head(rows, s.thread).digest
        for s in subjects
        if s.thread is not None and owns(of, known[s])
    }


def collect(conn: Connection, user: Person) -> Holding:
    """What the person holds of the archive's cases: their live expectations under the
    archive's expectation schema of a case of the archive's family's current vignette,
    each with its fork's base, and their live appendices' heads and cases with
    appendices on those vignettes. Writes nothing. Reads every catalog row the person
    and the archive are in, each of the person's expectations' divergence, and the
    cases bound to the archive's vignettes; all in one transaction."""
    if user.login == ARCHIVE:
        raise ValueError(f"{ARCHIVE!r} is what is exported into; it isn't exported")
    with conn.transaction():
        rows, store = Rows(conn), Store(conn)
        archive = People(conn).find(ARCHIVE)
        if archive is None:
            raise ValueError(f"no {ARCHIVE!r} yet; sync-archive loads it")
        subjects = [s for s in rows.involving(archive.id) if s.family is not None]
        known = read.abouts(rows, subjects)
        named = {
            s.family: name
            for s in subjects
            if s.family is not None
            and owns(archive.id, known[s])
            and (name := known[s].name) is not None
        }
        current = {b.family: b.vignette for b in rows.bindings(named)}
        vignettes = {named[f]: v for f, v in current.items()}
        by_vignette = {v: id for id, v in vignettes.items()}
        schemas = set(_heads(rows, "expectation_schema", archive.id).values())
        if len(schemas) != 1:
            raise ValueError(
                f"the archive holds {len(schemas)} expectation schemas, not one"
            )
        appendices: dict[str, Appended] = {}
        for thread, digest in _heads(rows, "appendix", user.id).items():
            appendix = resolve(store.get, digest, Appendix)
            if (id := by_vignette.get(appendix.vignette)) is not None:
                name = read.about(rows, Subject(thread=thread)).name
                appendices[digest] = Appended(
                    thread=thread,
                    case=id,
                    name=name or f"appendix-{thread}",
                    text=appendix.text,
                )
        held: list[Held] = []
        said: list[str] = []
        for thread, digest in sorted(_heads(rows, "expectation", user.id).items()):
            expectation = resolve(store.get, digest, Expectation)
            case = resolve(store.get, expectation.case, Case)
            id = by_vignette.get(case.vignette)
            if id is None:
                family = families.family_of(rows, expectation.case)
                if family in named:
                    said.append(
                        f"[export expectation] thread {thread}: skipped, its case is of "
                        + f"{named[family]}'s vignette before it changed at its source"
                    )
                continue
            if expectation.expectation_schema not in schemas:
                said.append(
                    f"[export expectation] thread {thread}: skipped, under another "
                    + "expectation schema than the data's"
                )
                continue
            diverged = threads.divergence(rows, thread)
            base = (
                None
                if diverged is None
                else resolve(store.get, diverged.base.digest, Expectation)
            )
            forked = base is not None and base.case == expectation.case
            held.append(
                Held(
                    thread=thread,
                    digest=digest,
                    case=id,
                    appendices=case.appendices,
                    forked=forked,
                    base=base.data if forked and base is not None else None,
                    data=expectation.data,
                )
            )
        cases = tuple(
            (by_vignette[vignette], case.appendices)
            for digest, vignette in rows.bound_to(list(by_vignette), "case")
            if (case := resolve(store.get, digest, Case)).appendices
            and any(a in appendices for a in case.appendices)
        )
    return Holding(
        login=user.login,
        vignettes=vignettes,
        appendices=appendices,
        expectations=tuple(held),
        cases=cases,
        said=tuple(said),
    )


@dataclass
class _Merge:
    holding: Holding
    cases: dict[str, _Case]
    lines: list[str] = field(default_factory=list[str])
    same: int = 0

    # Policy: a person's appendix is named as its thread is, else by the thread; a name
    # the data gives another text is suffixed with the person's login.
    def appendix(self, digest: str) -> str:
        appended = self.holding.appendices[digest]
        login, id, name = self.holding.login, appended.case, appended.name
        case = self.cases[id]
        held = case.appendices()
        if name in held:
            taken, n = f"{name}-{login}", 2
            while taken in held:
                taken, n = f"{name}-{login}-{n}", n + 1
            self.lines.append(
                f"[export appendix] {name} for {id}: added as {taken}, the data's "
                + f"{name} being another text {short(digest)}"
            )
            name = taken
        else:
            self.lines.append(
                f"[export appendix] {name} for {id}: added {short(digest)}"
            )
        held[name] = appended.text
        case.names[digest] = name
        case.changed = True
        return name

    def place(self, id: str, digests: tuple[str, ...]) -> tuple[str, ...] | str:
        held = self.cases[id]
        mine = self.holding.appendices
        if stray := [d for d in digests if d not in held.names and d not in mine]:
            return (
                f"its case sends appendix {short(stray[0])}, neither the data's nor "
                + f"the head of one of {self.holding.login}'s"
            )
        appended = tuple(
            held.names[d] if d in held.names else self.appendix(d) for d in digests
        )
        if held.entry(appended) is None:
            withs = cast(list[dict[str, Any]], held.table.setdefault("with", []))
            withs.append({"appendices": list(appended)})
            held.changed = True
            self.lines.append(f"[export case] {_named(id, appended)}: added")
        return appended

    def expectation(self, held: Held) -> None:
        placed = self.place(held.case, held.appendices)
        if isinstance(placed, str):
            self.lines.append(
                f"[export expectation] thread {held.thread}: skipped, {placed}"
            )
            return
        named = _named(held.case, placed)
        entry = self.cases[held.case].entry(placed)
        assert entry is not None
        ours: _Held = entry.get("targets", _ABSENT)
        clashes: list[str] = []
        if held.forked:
            written = merged(held.base, ours, held.data, "", clashes)
            replaced = False
        else:
            written = held.data
            replaced = not isinstance(ours, _Absent) and ours != written
        if written == ours:
            self.same += 1
            return
        try:
            _ = _value(written, "")
        except ValueError as e:
            self.lines.append(f"[export expectation] {named}: skipped, {e}")
            return
        if isinstance(written, _Absent):
            _ = entry.pop("targets", None)
        else:
            entry["targets"] = written
        self.cases[held.case].changed = True
        said = f"[export expectation] {named}: written {short(held.digest)}"
        if replaced:
            said += ", in place of the data's"
        if clashes:
            said += (
                f", {self.holding.login}'s taken where the data changed too: "
                + ", ".join(clashes)
            )
        self.lines.append(said)


def _named(id: str, appended: tuple[str, ...]) -> str:
    return f"{id} with {', '.join(appended)}" if appended else id


def _read(data: Path) -> dict[Path, dict[str, Any]]:
    files: dict[Path, dict[str, Any]] = {}
    for path in sorted(data.glob("cases*.toml")):
        with path.open("rb") as f:
            files[path] = tomllib.load(f)
    return files


def merge(
    holding: Holding, data: Path, only: Collection[str] = (), dry: bool = False
) -> list[str]:
    """Write the holding into the data set's cases files: each expectation merged
    onto the data's by what changed since its fork's base (whole where it is no fork),
    the person's value taken where both changed, with the appendices and cases with
    appendices it needs; `only` narrows it to those cases. Rewrites only the cases it
    changes, each case's tables as one, once they read back as merged and load; with
    `dry`, writes nothing. Reads the data set's cases files, and no store."""
    files = _read(data)
    loaded = load_cases(data)
    if unknown := sorted(set(only) - set(loaded)):
        raise ValueError(f"no case {', '.join(unknown)} in {data}")
    if missing := sorted(set(only) - set(holding.vignettes)):
        raise ValueError(
            f"the archive holds no case {', '.join(missing)}; sync-archive loads it"
        )
    cases: dict[str, _Case] = {}
    for path, tables in files.items():
        for id, table in cast(
            dict[str, dict[str, Any]], tables.get("case", {})
        ).items():
            vignette = holding.vignettes.get(id)
            if vignette is None or (only and id not in only):
                continue
            case = _Case(path, table, vignette)
            for name, text in cast(dict[str, str], table.get("appendices", {})).items():
                made = Appendix(vignette=vignette, text=clean(text, ["newlines.lf@1"]))
                case.names[made.digest] = name
            cases[id] = case
    run = _Merge(holding, cases, list(holding.said))
    for held in holding.expectations:
        if held.case in cases:
            run.expectation(held)
        elif not only:
            run.lines.append(
                f"[export expectation] thread {held.thread}: skipped, the data names "
                + f"no case {held.case}"
            )
    for id, digests in holding.cases:
        if id in cases:
            _ = run.place(id, digests)
    if run.same:
        run.lines.append(
            f"[export expectation] {run.same} of {holding.login}'s as the data has "
            + ("it" if run.same == 1 else "them")
        )
    return run.lines + _written(files, cases, data, dry)


def _written(
    files: dict[Path, dict[str, Any]], cases: dict[str, _Case], data: Path, dry: bool
) -> list[str]:
    changed = [(id, c) for id, c in cases.items() if c.changed]
    if not changed:
        return ["[export] nothing to write"]
    texts: dict[Path, str] = {}
    lines: list[str] = []
    for id, case in changed:
        text = texts.get(case.path) or case.path.read_text()
        try:
            text, commented = rewritten(text, id, case.table)
        except ValueError as e:
            raise ValueError(f"{case.path}: {e}") from None
        if commented:
            lines.append(
                f"[export case] {id}: its comments left out of {case.path.name}"
            )
        texts[case.path] = text
    for path, text in texts.items():
        if tomllib.loads(text) != files[path]:
            raise AssertionError(f"{path} would read as other than what was merged")
    with tempfile.TemporaryDirectory() as checking:
        for path in data.glob("cases*.toml"):
            _ = (Path(checking) / path.name).write_text(
                texts.get(path) or path.read_text()
            )
        _ = load_cases(Path(checking))
    for path, text in sorted(texts.items()):
        n = sum(c.path == path for _, c in changed)
        verb = "would write" if dry else "wrote"
        lines.append(f"[export] {verb} {n} case{'' if n == 1 else 's'} of {path.name}")
        if not dry:
            _ = path.write_text(text)
    return lines

import tomllib
from pathlib import Path
from typing import Any

import pytest
from pydantic import JsonValue

from chatddx.catalog import Entry, EntryField, Subject, threads
from chatddx.cli import main
from chatddx.curation import collect, load_cases, merge, provision, sync
from chatddx.curation.export import merged, rewritten
from chatddx.curation.test.cases import vignettes
from chatddx.factors.base import Fingerprint
from chatddx.factors.bundle import Registry
from chatddx.factors.cases import Appendix, Case, Vignette
from chatddx.factors.scoring import Expectation
from chatddx.identity import Person, owns
from chatddx.store import Catalog, People, Rows, Store
from chatddx.store.store import Connection
from chatddx.test.world import WORLDS, copied, edit, world_plan


def _vignette(id: str) -> Vignette:
    raw = vignettes().fetch(id)
    return Vignette(source="test", id=id, fingerprint=Fingerprint.of(raw))


def _mine(conn: Connection, alice: Person, case: str) -> tuple[int, Expectation]:
    rows = Rows(conn)
    [(edit, _)] = [
        (e, a) for e, a in threads.expecting(rows, [case])[case] if owns(alice.id, a)
    ]
    held = Store(conn).get(edit.digest)
    assert isinstance(held, Expectation)
    return edit.thread, held


def _expect(conn: Connection, alice: Person, case: str, data: JsonValue) -> str:
    store, catalog = Store(conn), Catalog(conn)
    thread, held = _mine(conn, alice, case)
    registry = store.load([held.digest])
    made = registry.add(held.model_copy(update={"data": data}))
    _ = store.add(registry, [made])
    _ = catalog.edit(thread, made, alice.id)
    return made


def test_a_merge_takes_what_either_changed_and_the_person_s_where_both_did() -> None:
    base: JsonValue = {"a": 1, "b": 1, "notes": [{"author": "carol", "c": "x"}]}
    ours: JsonValue = {"a": 2, "b": 2, "notes": [{"author": "carol", "c": "y"}]}
    theirs: JsonValue = {
        "a": 1,
        "b": 3,
        "c": 1,
        "notes": [{"author": "carol", "c": "x"}, {"author": "alice", "c": "z"}],
    }
    clashes: list[str] = []
    assert merged(base, ours, theirs, "", clashes) == {
        "a": 2,
        "b": 3,
        "notes": [{"author": "carol", "c": "y"}, {"author": "alice", "c": "z"}],
        "c": 1,
    }
    assert clashes == ["/b"]
    assert merged(base, ours, {"a": 1}, "", []) == {"a": 2}
    assert merged(base, ours, {"a": 1, "b": 1}, "", clashes := []) == {"a": 2, "b": 2}
    assert clashes == ["/notes"]


@pytest.mark.slow
def test_each_world_s_cases_are_written_as_they_read() -> None:
    for path in sorted(WORLDS.glob("*/_data/cases-*.toml")):
        text = path.read_text()
        held: dict[str, Any] = tomllib.loads(text)
        for id, table in held["case"].items():
            written, commented = rewritten(text, id, table)
            assert tomllib.loads(written) == held, f"{path}: case.{id}"
            assert not commented


@pytest.mark.parametrize("template", ["loaded"], indirect=True)
@pytest.mark.slow
def test_an_export_writes_a_person_s_changes_and_a_sync_loads_them(
    conn: Connection,
    alice: Person,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world = copied(tmp_path)
    data = world / "_data"
    store, catalog, rows = Store(conn), Catalog(conn), Rows(conn)
    _ = provision(conn, alice, giftbag=True)
    crlf, noted, bom = (
        Case(vignette=_vignette(i)).digest for i in ("crlf", "noted", "bom")
    )
    unchanged = data.joinpath("cases-en.toml").read_text()
    assert merge(collect(conn, alice), data)[-1] == "[export] nothing to write"

    _, held = _mine(conn, alice, crlf)
    assert isinstance(held.data, dict)
    mine: dict[str, JsonValue] = {
        **held.data,
        "warning": {"pattern": "warfarin"},
        "dont_miss": False,
    }
    _ = _expect(conn, alice, crlf, mine)
    _, held = _mine(conn, alice, noted)
    assert isinstance(held.data, dict) and isinstance(held.data["notes"], list)
    alices: JsonValue = {"author": "alice", "comment": "Laktat.\nOch blododling."}
    noting: JsonValue = {**held.data, "notes": [*held.data["notes"], alices]}
    _ = _expect(conn, alice, noted, noting)
    thread, held = _mine(conn, alice, bom)
    catalog.note(Subject(thread=thread), Entry(field=EntryField.DELETED), alice.id)
    registry = store.load([held.digest])
    cap: JsonValue = {"diagnosis": {"pattern": "cap"}}
    own = registry.add(held.model_copy(update={"data": cap}))
    _ = store.add(registry, [own])
    _ = catalog.create(own, alice.id)

    vignette = _vignette("whitespace")
    labs = Appendix(vignette=vignette, text="CRP 180 mg/L, leukocytes 16.").digest
    registry = Registry()
    ct = registry.add(Appendix(vignette=vignette, text="CT: free air."))
    _ = store.add(registry, [ct])
    _ = catalog.create(ct, alice.id, name="labs")
    registry = store.load([labs, ct])
    both = registry.add(Case(vignette=vignette, appendices=(labs, ct)))
    _ = store.add(registry, [both])
    registry = store.load([held.expectation_schema, both])
    targets: JsonValue = {"diagnosis": {"pattern": "perforat*"}}
    made = registry.add(
        Expectation(case=both, expectation_schema=held.expectation_schema, data=targets)
    )
    _ = store.add(registry, [made])
    _ = catalog.create(made, alice.id)

    edit(
        data / "cases-en.toml",
        'targets.warning.pattern = "anticoagula* | warfarin"',
        'targets.warning.pattern = "anticoagula*"\n'
        + 'targets.disposition.text = "Neurosurgery."',
    )
    edit(data / "cases-en.toml", 'author = "dave"', 'author = "erin"')
    before = data.joinpath("cases-en.toml").read_text()
    holding = collect(conn, alice)
    lines = merge(holding, data, dry=True)
    assert lines[-1] == "[export] would write 4 cases of cases-en.toml"
    assert data.joinpath("cases-en.toml").read_text() == before
    printed = tmp_path / "alice.json"
    _ = printed.write_text(holding.model_dump_json())
    _ = capsys.readouterr()
    main(["export-data", "--from", str(printed), "--data", str(data), "--dry-run"])
    assert capsys.readouterr().out.splitlines() == lines
    assert merge(holding, data) == [
        *lines[:-1],
        "[export] wrote 4 cases of cases-en.toml",
    ]
    said = "\n".join(lines)
    assert "[export expectation] crlf: written" in said
    assert "alice's taken where the data changed too: /warning/pattern" in said
    assert "[export expectation] bom: written" in said
    assert "in place of the data's" in said
    assert "[export appendix] labs for whitespace: added as labs-alice" in said
    assert "[export case] whitespace with labs, labs-alice: added" in said
    assert "[export expectation] 7 of alice's as the data has them" in said

    cases = load_cases(data)
    assert cases["crlf"].targets == {
        **mine,
        "disposition": {"pattern": "admit* | neurosurg*", "text": "Neurosurgery."},
    }
    assert cases["bom"].targets == {"diagnosis": {"pattern": "cap"}}
    notes = cases["noted"].targets
    assert isinstance(notes, dict) and isinstance(notes["notes"], list)
    assert [n["author"] for n in notes["notes"] if isinstance(n, dict)] == [
        "carol",
        "erin",
        "alice",
    ]
    assert cases["whitespace"].appendices["labs-alice"] == "CT: free air."
    assert cases["whitespace"].ordered[-1].appendices == ("labs", "labs-alice")
    assert cases["whitespace"].ordered[-1].targets == targets
    written = data.joinpath("cases-en.toml").read_text()
    assert written.count("[case.matched]") == 1
    assert written.split("[case.matched]")[1].split("\n\n")[0] in unchanged
    again = merge(collect(conn, alice), data)
    assert again[-1] == "[export] nothing to write"
    assert not [l for l in again if ": written" in l or ": added" in l]

    _ = sync(conn, world_plan(world, data), cases, vignettes())
    archive = People(conn).find("archive")
    assert archive is not None
    [head] = [
        e for e, a in threads.expecting(rows, [crlf])[crlf] if owns(archive.id, a)
    ]
    synced = store.get(head.digest)
    assert isinstance(synced, Expectation)
    assert synced.data == cases["crlf"].targets


def test_export_data_command(
    db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DB_NAME", db)
    world = copied(tmp_path)
    with pytest.raises(SystemExit, match="no person with login 'nobody'"):
        main(["export-data", "nobody", "--world", str(world)])
    with pytest.raises(SystemExit, match="'archive' is what is exported into"):
        main(["export-data", "archive", "--world", str(world)])
    with pytest.raises(SystemExit, match="none is no directory"):
        main(["export-data", "nobody", "--data", str(tmp_path / "none")])
    with pytest.raises(SystemExit, match="give a person's login, or --from"):
        main(["export-data", "--world", str(world)])
    with pytest.raises(SystemExit, match="give a person's login, or --from"):
        main(["export-data", "alice", "--from", "-", "--world", str(world)])
    with pytest.raises(SystemExit, match="--json prints what the store holds"):
        main(["export-data", "alice", "--json", "--data", str(world / "_data")])
    old = tmp_path / "old.json"
    _ = old.write_text('{"version": 0}')
    with pytest.raises(SystemExit, match="no export of format 1, .* but of 0"):
        main(["export-data", "--from", str(old), "--world", str(world)])
    _ = old.write_text('{"version": 1}')
    with pytest.raises(SystemExit, match="validation errors? for Holding"):
        main(["export-data", "--from", str(old), "--world", str(world)])

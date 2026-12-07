from datetime import timedelta
from pathlib import Path

import pytest

from chatddx.bench import Bench
from chatddx.bench.test.helpers import SOURCE
from chatddx.curation import sync
from chatddx.factors.base import Invalid
from chatddx.identity import Person
from chatddx.inventory import Inventory
from chatddx.runner import Online
from chatddx.store.store import Connection
from chatddx.test.world import (
    CASES,
    LINES,
    MISTRAL,
    MISTRAL_ARTIFACT,
    copied,
    faked,
    world_plan,
)


def _cut(path: Path, start: str, end: str) -> None:
    text = path.read_text()
    _ = path.write_text(text[: text.index(start)] + text[text.index(end) :])


def _without_mistral(to: Path) -> Path:
    world = copied(to)
    _cut(
        world / "engines.toml",
        "[local_model.mistral-7b]",
        "[local_model.qwen3-8b-bare]",
    )
    _cut(world / "engines.toml", f'[local_engine."{MISTRAL}"]', "[remote_model.")
    _cut(world / "endpoints.toml", f'[endpoint."{MISTRAL}"]', '[endpoint."unknown@')
    _cut(world / "inventory.toml", f'"{MISTRAL}" =', '"qwen3-bare@fake" =')
    return world


def _lines(said: list[str]) -> list[str]:
    return [line for line in said if line.startswith("[archive ") and "mistral" in line]


@pytest.mark.parametrize("template", ["curated"], indirect=True)
@pytest.mark.slow
def test_a_model_the_world_drops_is_deleted_and_comes_back_with_its_configurations(
    tmp_path: Path, conn: Connection, world: Inventory, alice: Person
) -> None:
    bench = Bench(conn, alice, world)
    mistral = bench.handle_named(MISTRAL_ARTIFACT)
    _ = bench.save(bench.variation(LINES, {"model": mistral.weights}), "on-mistral")
    mine = bench.thread("on-mistral", "configuration")[0].thread
    cases = [bench.family("crlf").case]
    with faked(world, bench.store.get, MISTRAL):
        running = bench.start(bench.variation(mine), None, cases, (7,)).first
        running.send()
        _ = running.finish()

    away = sync(conn, world_plan(_without_mistral(tmp_path)), CASES, SOURCE)
    assert sorted(_lines(away)) == [
        f"[archive engine.local] {MISTRAL}: pruned, not in the data",
        "[archive facts] test/mistral-7b: pruned, not in the data",
        f"[archive model.local] {MISTRAL_ARTIFACT}: pruned, not in the data",
    ]
    endpoints = {n: e for n, e in world.endpoints.items() if n != MISTRAL}
    cleared = {n: c for n, c in world.cleared.items() if n != MISTRAL}
    gone = Bench(
        conn,
        alice,
        world.model_copy(update={"endpoints": endpoints, "cleared": cleared}),
    )
    assert gone.handle(mistral.weights).deleted
    with pytest.raises(Invalid, match=f"model {MISTRAL_ARTIFACT} is deleted"):
        _ = gone.at(gone.variation(mine))
    assert [gone.titled(r).name for r in gone.runs()] == ["on-mistral"]
    assert mine not in gone.behind_own()

    back = sync(conn, world_plan(), CASES, SOURCE)
    assert all(": restored " in line for line in _lines(back))
    again = Bench(conn, alice, world)
    assert again.handle(mistral.weights) == mistral
    assert again.at(again.variation(mine)).name == MISTRAL


@pytest.mark.parametrize("template", ["curated"], indirect=True)
def test_a_model_a_host_swaps_out_is_refused_where_it_runs_till_swapped_back(
    conn: Connection, world: Inventory, alice: Person
) -> None:
    online = Online(world, timedelta(hours=1), timedelta(seconds=1))
    bench = Bench(conn, alice, world, online=online)
    mistral = bench.handle_named(MISTRAL_ARTIFACT)
    _ = bench.save(bench.variation(LINES, {"model": mistral.weights}), "on-mistral")
    mine = bench.variation("on-mistral")
    online.start(bench.store.get)
    try:
        with pytest.raises(Invalid, match=f"model {MISTRAL_ARTIFACT} isn't served now"):
            _ = bench.at(mine)
        assert (mistral, bench.endpoint(MISTRAL)) in bench.handles()
        with faked(world, bench.store.get, MISTRAL):
            online.probe()
            assert bench.at(mine).name == MISTRAL
    finally:
        online.stop()

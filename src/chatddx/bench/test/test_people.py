import pytest

from chatddx.bench import Bench, NotFound, TriedVariation
from chatddx.identity import Person
from chatddx.inventory import Inventory
from chatddx.store.store import Connection
from chatddx.test.world import LINES, QWEN, QWEN_ARTIFACT, REMOTE


def closed_to(inventory: Inventory, endpoint: str, *people: str) -> Inventory:
    spec = inventory.endpoint(endpoint).model_copy(update={"people": people})
    return inventory.model_copy(
        update={"endpoints": {**inventory.endpoints, endpoint: spec}}
    )


def offered(bench: Bench) -> list[str]:
    return [at.name for _, at in bench.handles() if at is not None]


@pytest.mark.usefixtures("fake")
def test_a_person_an_endpoint_doesn_t_name_neither_sees_nor_runs_at_it(
    conn: Connection, alice: Person, world: Inventory
) -> None:
    def started(bench: Bench) -> None:
        variation: TriedVariation = bench.variation(LINES)
        case = bench.family("noted").case
        _ = bench.start(variation, QWEN, [case], (7,))

    hers = Bench(conn, alice, closed_to(world, QWEN, alice.login))
    assert QWEN in offered(hers)
    started(hers)

    others = Bench(conn, alice, closed_to(world, QWEN, "bob"))
    assert QWEN not in offered(others)
    with pytest.raises(NotFound, match=f"no endpoint '{QWEN}'"):
        started(others)
    with pytest.raises(ValueError, match="no endpoint here serves model"):
        _ = others.served(others.handle_named(QWEN_ARTIFACT))


def test_what_is_served_elsewhere_is_offered_last(bench: Bench) -> None:
    assert offered(bench)[-1] == REMOTE

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from chatddx.fake_vllm.served import Served
from chatddx.fake_vllm.server import serving
from chatddx.identity import Person
from chatddx.inventory import Inventory, start_up
from chatddx.portal.test.helpers import settled, shown, started, world_served
from chatddx.store import People, Store
from chatddx.store.store import Connection
from chatddx.test.world import QWEN, QWEN_ARTIFACT, free_world

__all__ = ["world_served"]

KEY = "sk-alice-0123456789wxyz"
FORM = {"service": "OpenAI", "key": KEY}


@pytest.fixture
def world() -> Inventory:
    held = free_world()
    spec = held.endpoint(QWEN).model_copy(update={"own_key": "OpenAI"})
    return held.model_copy(update={"endpoints": {**held.endpoints, QWEN: spec}})


@pytest.fixture
def keyed(world: Inventory, conn: Connection) -> Iterator[None]:
    startup = start_up(world, Store(conn).get, QWEN)
    argv = [*startup.argv[1:], "--api-key", KEY]
    with serving([Served.of(startup.argv[0], argv)]):
        yield


def offered(signed: TestClient) -> bool:
    held = shown(signed, "/").split('id="home-props">', 1)[1].split("</script>", 1)[0]
    return QWEN_ARTIFACT in {m["name"] for m in json.loads(held)["models"]}


@pytest.mark.slow
@pytest.mark.usefixtures("keyed")
def test_a_key_is_kept_once_it_is_taken_and_runs_its_person_s_runs(
    signed: TestClient, conn: Connection, alice: Person
) -> None:
    assert 'href="/keys"' in shown(signed, "/") and not offered(signed)
    with pytest.raises(AssertionError, match="needs your own OpenAI key"):
        _ = started(signed)

    for wrong in (KEY + "x", "two\nlines", "ö"):
        got = signed.post("/keys", data={**FORM, "key": wrong})
        assert got.status_code == 422 and "OpenAI refuses this key" in got.text
        assert wrong not in got.text and People(conn).keys(alice.id) == {}

    kept = signed.post("/keys", data={**FORM, "key": f" {KEY}\n"})
    assert (kept.status_code, kept.headers["location"]) == (303, "/keys")
    page = shown(signed, "/keys")
    assert "…wxyz" in page and KEY not in page
    assert offered(signed)

    run = started(signed)
    _ = settled(signed, run)
    stored = conn.execute(
        "SELECT payload FROM ledger.run_stage UNION ALL SELECT payload FROM ledger.run_item"
    ).fetchall()
    assert stored and not any(KEY in str(p) for (p,) in stored)

    assert signed.post("/keys", data={**FORM, "key": ""}).status_code == 303
    assert People(conn).keys(alice.id) == {}


def test_a_key_is_kept_unchecked_while_its_service_can_t_be_reached(
    signed: TestClient, conn: Connection, alice: Person
) -> None:
    assert signed.post("/keys", data=FORM).status_code == 303
    assert People(conn).keys(alice.id) == {"OpenAI": KEY}
    assert signed.post("/keys", data={**FORM, "service": "other"}).status_code == 404


def test_keys_are_the_signed_in_person_s_alone(
    client: TestClient, signed: TestClient, served: FastAPI
) -> None:
    assert client is signed
    with_origin = {"sec-fetch-site": "cross-site"}
    assert signed.post("/keys", data=FORM, headers=with_origin).status_code == 403
    out = TestClient(served, base_url="https://testserver", follow_redirects=False)
    assert out.get("/keys").status_code == 303
    assert out.post("/keys", data=FORM).status_code == 303

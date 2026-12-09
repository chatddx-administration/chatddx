import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from chatddx.curation.write import provision
from chatddx.identity import Person
from chatddx.portal.test.helpers import compose_props, settled, shown, world_served
from chatddx.store import People
from chatddx.store.store import Connection
from chatddx.test.helpers import PASSWORD

__all__ = ["world_served"]

GENERATION = {"kind": "configuration", "purpose": "generation"}


@pytest.fixture
def bob(conn: Connection) -> Person:
    people = People(conn)
    found = people.add("bob", "Bob")
    people.set_password(found.id, PASSWORD)
    _ = provision(conn, found, giftbag=False)
    return found


@pytest.fixture
def ward(conn: Connection, alice: Person, bob: Person) -> int:
    people = People(conn)
    held = people.add_group("ward")
    people.join(held.id, alice.id)
    people.join(held.id, bob.id)
    return held.id


@pytest.fixture
def as_bob(served: FastAPI, signed: TestClient, bob: Person) -> Iterator[TestClient]:
    # Non-evident: `signed` runs the app's lifespan and its worker, which this one shares.
    _ = signed
    held = TestClient(served, base_url="https://testserver", follow_redirects=False)
    form = {"login": bob.login, "password": PASSWORD, "next": "/"}
    assert held.post("/sign-in", data=form).status_code == 303
    yield held
    held.close()


def viewing(client: TestClient, group: int | None) -> None:
    form = {"group": "" if group is None else str(group), "next": "/compose"}
    got = client.post("/view", data=form)
    assert (got.status_code, got.headers["location"]) == (303, "/compose")


def listed(page: str) -> list[str]:
    listing = page.split('<nav aria-label="Configurations"', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'href="/compose/(\d+)"', listing)


def alices(signed: TestClient) -> list[dict[str, Any]]:
    query = {**GENERATION, "owner": "alice"}
    found = signed.get("/api/threads", params=query).json()
    return sorted(found, key=lambda t: t["name"] or t["title"])


@pytest.mark.usefixtures("ward")
def test_the_header_offers_the_person_alone_and_each_group_they_are_in(
    signed: TestClient, conn: Connection, bob: Person
) -> None:
    elsewhere = People(conn).add_group("night shift")
    People(conn).join(elsewhere.id, bob.id)
    page = shown(signed, "/runs")
    offered = page.split('action="/view"', 1)[1].split("</form>", 1)[0]
    assert re.findall(r'<button[^>]*name="group" value="(\d*)"', offered) == [
        "",
        str(People(conn).find_group("ward").id),  # pyright: ignore[reportOptionalMemberAccess]
    ]
    assert 'value="" aria-current="true"' in offered
    assert ">Alice<" in offered and ">ward<" in offered and "night shift" not in offered


def test_a_group_picked_is_kept_and_one_not_joined_is_refused(
    signed: TestClient, conn: Connection, ward: int
) -> None:
    viewing(signed, ward)
    page = shown(signed, "/runs")
    assert f'value="{ward}" aria-current="true"' in page
    viewing(signed, None)
    assert 'value="" aria-current="true"' in shown(signed, "/runs")

    other = People(conn).add_group("night shift")
    got = signed.post("/view", data={"group": str(other.id), "next": "/compose"})
    assert got.status_code == 404
    assert 'value="" aria-current="true"' in shown(signed, "/runs")


def test_a_group_left_falls_back_to_the_person_alone(
    signed: TestClient, conn: Connection, alice: Person, ward: int
) -> None:
    viewing(signed, ward)
    People(conn).leave(ward, alice.id)
    page = shown(signed, "/runs")
    assert 'action="/view"' not in page


@pytest.mark.slow
def test_in_a_group_s_view_compose_lists_every_member_s_configurations(
    signed: TestClient, as_bob: TestClient, ward: int
) -> None:
    theirs = [str(t["id"]) for t in alices(signed)]
    assert theirs
    assert as_bob.get("/compose").status_code == 200
    assert broken(as_bob, int(theirs[0]))["gatherings"] == []

    viewing(as_bob, ward)
    got = as_bob.get("/compose")
    assert got.headers["location"] == f"/compose/{theirs[0]}"
    assert listed(shown(as_bob, f"/compose/{theirs[0]}")) == theirs

    viewing(signed, ward)
    assert listed(shown(signed, f"/compose/{theirs[0]}")) == theirs


def runs_of(client: TestClient, configuration: int) -> list[dict[str, Any]]:
    found = client.get("/api/runs", params={"limit": 200}).json()
    return [r for r in found if r["ran"]["configuration"] == configuration]


def broken(client: TestClient, configuration: int) -> dict[str, Any]:
    got = client.get(f"/api/threads/{configuration}/breakdown")
    assert got.status_code == 200, got.text
    return got.json()


@pytest.mark.usefixtures("fake")
@pytest.mark.slow
def test_in_a_group_s_view_both_see_one_breakdown_and_each_adds_to_it(
    signed: TestClient, as_bob: TestClient, ward: int
) -> None:
    mine = alices(signed)[0]["id"]
    compose = f"/compose/{mine}"
    assert signed.post(f"{compose}/runs").status_code == 303
    for r in runs_of(signed, mine):
        _ = settled(signed, r["id"])
    assert len(broken(signed, mine)["gatherings"]) == 1

    viewing(as_bob, ward)
    viewing(signed, ward)
    seen = compose_props(shown(as_bob, compose))["baseline"]
    assert (seen["whole"], seen["running"]) == (True, False)
    assert seen["runs"] == compose_props(shown(signed, compose))["baseline"]["runs"]
    assert broken(as_bob, mine) == broken(signed, mine)

    assert as_bob.post(f"{compose}/runs").status_code == 303
    added = [r for r in runs_of(as_bob, mine) if r["id"] not in seen["runs"]]
    assert added
    for r in added:
        _ = settled(as_bob, r["id"])
    together = broken(signed, mine)
    assert broken(as_bob, mine) == together
    assert len(together["gatherings"]) == 2
    first, second = together["gatherings"]
    assert not second["point"]["stale"]
    assert [e is None for e in second["estimates"]] == [
        e is None for e in first["estimates"]
    ]

    viewing(signed, None)
    assert len(broken(signed, mine)["gatherings"]) == 1
    assert not {r["id"] for r in added} & {r["id"] for r in runs_of(signed, mine)}

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from chatddx.curation.write import provision
from chatddx.identity import Person
from chatddx.portal.test.helpers import (
    compose_props,
    props,
    settled,
    shown,
    world_served,
)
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


@pytest.mark.usefixtures("fake")
@pytest.mark.slow
def test_a_case_is_scored_against_each_doctor_s_pattern_and_shown_alike_to_both(
    signed: TestClient, as_bob: TestClient, conn: Connection, bob: Person, ward: int
) -> None:
    _ = provision(conn, bob)
    mine = alices(signed)[0]["id"]
    compose = f"/compose/{mine}"
    assert signed.post(f"{compose}/runs").status_code == 303
    runs = runs_of(signed, mine)
    for r in runs:
        _ = settled(signed, r["id"])

    page = next(
        f["id"]
        for f in signed.get("/api/families").json()
        if f["case"] in runs[0]["cases"] and f["name"] == "crlf"
    )
    review = f"/review/{page}"
    for client, pattern in ((signed, "xyzzy"), (as_bob, "fake & diagnosis*")):
        editor = props(shown(client, review))["expected"]["editor"]
        changed = {
            "head": editor["head"],
            "component": {
                "kind": "expectation",
                "case": editor["case"],
                "expectation_schema": editor["schema"],
                "data": {**editor["data"], "diagnosis": {"pattern": pattern}},
            },
        }
        got = client.post(f"/api/threads/{editor['thread']}/edits", json=changed)
        assert got.status_code == 201, got.text
    assert 'data-other="bob"' in shown(signed, review)
    assert 'data-other="alice"' in shown(as_bob, review)

    assert compose_props(shown(signed, compose))["baseline"]["behind"]
    assert signed.post(f"{compose}/runs").status_code == 303
    for r in runs:
        _ = settled(signed, r["id"])
    viewing(as_bob, ward)
    assert compose_props(shown(as_bob, compose))["baseline"]["whole"]
    viewing(signed, ward)
    assert broken(signed, mine) == broken(as_bob, mine)
    viewing(signed, None)
    assert compose_props(shown(signed, compose))["baseline"]["whole"]

    case = editor["case"]
    score, item = next(
        (s["score"], i)
        for r in runs
        for s in signed.get(f"/api/runs/{r['id']}/scores").json()
        for i in s["items"]
        if i["case"] == case and i["view"] == 0 and i["value"] is not None
    )
    at = f"/scores/{score}/{case}/{item['replicate']}/0"
    both = [shown(signed, f"{at}?voice={n}") for n in (0, 1)]
    assert all("alice" in p and "bob" in p for p in both)
    assert sum("xyzzy" in p for p in both) == 1
    assert 'role="alert"' not in both[0] + both[1]
    assert signed.get(f"{at}?voice=2").status_code == 404


def test_in_a_group_s_view_taking_and_replacing_leaves_a_member_s_expectation(
    signed: TestClient, as_bob: TestClient, conn: Connection, bob: Person, ward: int
) -> None:
    _ = provision(conn, bob)
    query = {"kind": "expectation", "owner": "alice"}
    before = [t["id"] for t in signed.get("/api/threads", params=query).json()]
    viewing(as_bob, ward)
    got = as_bob.post(f"/api/threads/{before[0]}/takes", json={"replace": True})
    assert got.status_code == 201, got.text
    assert [t["id"] for t in signed.get("/api/threads", params=query).json()] == before

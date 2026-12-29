from typing import Annotated
from urllib.error import HTTPError

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import RedirectResponse

from chatddx.api.people import ConnDep
from chatddx.api.state import state
from chatddx.bench import NotFound
from chatddx.factors.base import Invalid
from chatddx.identity import Person
from chatddx.runner.wire import served
from chatddx.store import People

from .pages import PersonDep, page

router = APIRouter()


@router.get("/keys")
def keys(request: Request, conn: ConnDep, person: PersonDep) -> Response:
    held = People(conn).keys(person.id)
    return page(
        request,
        "keys.html",
        person=person,
        services=[
            (service, list(urls), held.get(service, "")[-4:])
            for service, urls in _asking(request, person).items()
        ],
    )


@router.post("/keys")
def keeping(
    request: Request,
    conn: ConnDep,
    person: PersonDep,
    service: Annotated[str, Form()],
    key: Annotated[str, Form()] = "",
) -> Response:
    urls = _asking(request, person).get(service)
    if urls is None:
        raise NotFound(f"no endpoint asks {person.login} for a key at {service!r}")
    if key:
        key = key.strip()
        for url in set(urls.values()):
            _check(service, url, key)
    People(conn).keep_key(person.id, service, key or None)
    return RedirectResponse("/keys", 303)


def _asking(request: Request, person: Person) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    open_to = state(request).inventory.open_to(person.login)
    for name, spec in sorted(open_to.endpoints.items()):
        if spec.own_key is not None:
            found.setdefault(spec.own_key, {})[name] = str(spec.url)
    return found


# Policy: only a key refused isn't kept; one its service can't be asked about now is, as
# the gate asks again.
def _check(service: str, url: str, key: str) -> None:
    try:
        _ = served(url, secret=key, timeout=10.0)
    except (OSError, ValueError) as e:
        if isinstance(e, HTTPError) and e.code not in (401, 403):
            return
        if isinstance(e, (HTTPError, ValueError)):
            # Non-evident: a ValueError is http.client's, and quotes the key.
            raise Invalid.of(
                "%(service)s refuses this key: check that it is copied whole and may "
                + "list models",
                service=service,
            ) from None

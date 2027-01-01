import json
import threading
from collections.abc import Sequence

from pydantic import JsonValue

from chatddx.factors.base import Resolver, resolve
from chatddx.factors.cases import Case
from chatddx.factors.engine import served_model_name
from chatddx.factors.facts import Effort
from chatddx.factors.response import message
from chatddx.facts import Facts
from chatddx.inventory import Inventory
from chatddx.runner import Refused
from chatddx.runner.gate import confirm
from chatddx.runner.send import send

from .coding import Ask
from .counting import Listing

MAX_TOKENS = 3000
_FAILURES = 10


class Failing(Exception):
    """An endpoint failed so many questions in a row that asking more is no use."""


def cleared(
    inventory: Inventory,
    get: Resolver,
    endpoints: Sequence[str],
    listings: Sequence[Listing],
) -> tuple[Listing, ...]:
    """The listings whose texts may be sent to every one of the endpoints: none that
    lists a text also listed for a case from a source, sensitive, that one of them isn't
    cleared for. Raises `Refused` for a source that isn't in the inventory."""
    barred: set[str] = set()
    sources: dict[str, bool] = {}
    for listing in listings:
        source = resolve(get, listing.answer[0], Case).vignette.source
        if source not in sources:
            try:
                sensitive = inventory.source(source).sensitive
            except LookupError as e:
                raise Refused(str(e)) from None
            sources[source] = not sensitive or all(
                source in inventory.cleared.get(e, ()) for e in endpoints
            )
        if not sources[source]:
            barred.update(listing.texts)
    return tuple(x for x in listings if barred.isdisjoint(x.texts))


def asking(
    inventory: Inventory,
    get: Resolver,
    facts: Facts,
    endpoint: str,
    effort: Effort,
) -> Ask:
    """Asks the engine at the endpoint, greedily, reasoning as the effort lands. Costs a
    request to confirm what it serves, then one a question, which is sensitive: whoever
    asks sees to it that the endpoint is cleared for it.

    Raises `Refused` where the endpoint can't be confirmed, and, when asked, `Failing`
    after ten failures in a row. Threads may ask at once."""
    try:
        spec = inventory.endpoint(endpoint)
    except LookupError as e:
        raise Refused(str(e)) from None
    if spec.people is not None:
        raise Refused(
            f"endpoint {endpoint!r} is open to {', '.join(spec.people)} alone"
        )
    model = served_model_name(spec.engine, get)
    secret = confirm(inventory, endpoint, model)
    body: dict[str, JsonValue] = {
        "model": model,
        "temperature": 0,
        "max_completion_tokens": MAX_TOKENS,
    }
    if (about := facts.about(spec.engine, get)) is not None:
        writes = about.reasoning.landing(effort).writes
        if writes.effort is not None:
            body["reasoning_effort"] = writes.effort
        if writes.chat_template_kwargs:
            body["chat_template_kwargs"] = writes.chat_template_kwargs
    guard = threading.Lock()
    failures = 0

    def ask(prompt: str, schema: dict[str, JsonValue]) -> JsonValue | None:
        nonlocal failures
        held: dict[str, JsonValue] = {
            "name": "output",
            "strict": True,
            "schema": schema,
        }
        call = send(
            str(spec.url),
            {
                **body,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_schema", "json_schema": held},
            },
            execution=spec.execution,
            secret=secret,
        )
        with guard:
            failures = 0 if call.error is None else failures + 1
            if failures >= _FAILURES:
                # Policy: an engine's message may quote the text, so only the status is
                # told.
                at = "no HTTP status" if call.status is None else f"HTTP {call.status}"
                raise Failing(
                    f"endpoint {endpoint!r} failed {failures} questions in a row, the "
                    + f"last with {at}"
                )
        said = message(call.response or {}).get("content")
        if call.error is not None or not isinstance(said, str):
            return None
        try:
            return json.loads(said)
        except ValueError:
            return None

    return ask

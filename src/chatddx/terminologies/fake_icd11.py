"""WHO's ICD-API as deployed locally, with a foundation of made-up entities, for where the
real one isn't deployed. No entity, term or code of ICD-11's is in it."""

import json
import threading
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar, override
from urllib.parse import parse_qs, urlsplit

from .fake_snomed import Fake
from .icd11 import API, URI

RELEASE = "2026-01"
DEPRECATED = "(deprecated)"

# Scope: what is awkward in the real one: an entity with two parents, a term of two
# entities, a deprecated term, one not translated, and an entity without a code.
FOUNDATION = (
    Fake("", (), {"en": ("Fake foundation",), "sv": ("Påhittad grund",)}),
    Fake("1", ("",), {"en": ("Glimmers",), "sv": ("Glimmersjukdomar",)}),
    Fake(
        "2",
        ("",),
        {"en": ("Lamp use",), "sv": ("Lamp use [No translation available]",)},
    ),
    Fake("11", ("1",), {"en": ("Glimmer fever", "GF"), "sv": ("Glimmerfeber",)}),
    Fake("12", ("1",), {"en": ("Glimmer lung",), "sv": ("Glimmerlunga", "GF")}),
    Fake(
        "111",
        ("11", "12"),
        {
            "en": ("Glimmer lung fever", f"Lamp lung {DEPRECATED}"),
            "sv": ("Glimmerlungfeber", "Lamplunga"),
        },
    ),
)
CODES = {"1": "", "11": "FA01", "12": "FA02", "111": "FA02.1"}


@contextmanager
def served(
    foundation: Sequence[Fake] = FOUNDATION, codes: Mapping[str, str] = CODES
) -> Generator[str]:
    """The address it answers at, till the context ends."""

    class Handler(_Handler):
        entities: ClassVar[Mapping[str, Fake]] = {e.code: e for e in foundation}
        coded: ClassVar[Mapping[str, str]] = codes

    # Accommodating for: headers and body written apart, the second of which the kernel
    # would hold for 40 ms.
    Handler.disable_nagle_algorithm = True
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version: str = "HTTP/1.1"
    entities: ClassVar[Mapping[str, Fake]] = {}
    coded: ClassVar[Mapping[str, str]] = {}

    def do_GET(self) -> None:
        at = urlsplit(self.path)
        asked = parse_qs(at.query).get("releaseId", [RELEASE])
        answer: dict[str, Any] | None = None
        if self.headers["API-Version"] != API:
            self._send(400, {})
            return
        match at.path.split("/")[1:]:
            case ["icd", "entity", *rest] if asked == [RELEASE] and len(rest) < 2:
                answer = self._entity("".join(rest))
            case ["icd", "release", "11", release, "mms", code] if release == RELEASE:
                answer = {"code": self.coded[code]} if code in self.coded else None
            case _:
                pass
        self._send(404 if answer is None else 200, answer or {})

    def _entity(self, code: str) -> dict[str, Any] | None:
        entity = self.entities.get(code)
        if entity is None:
            return None
        asked = self.headers["Accept-Language"]
        language = asked if asked in entity.terms else "en"
        title, *synonyms = (
            {"@language": language, "@value": t} for t in entity.terms[language]
        )
        answer: dict[str, Any] = {"@id": _uri(code), "title": title}
        if synonyms:
            answer["synonym"] = [
                {"label": s}
                | ({"deprecated": True} if DEPRECATED in s["@value"] else {})
                for s in synonyms
            ]
        if children := [e for e, f in self.entities.items() if code in f.parents]:
            answer["child"] = [_uri(c) for c in children]
        if not code:
            answer["releaseId"] = RELEASE
        return answer

    def _send(self, status: int, answer: dict[str, Any]) -> None:
        body = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        pass


def _uri(code: str) -> str:
    return f"{URI}/{code}" if code else URI

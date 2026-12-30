import http.client
import json
import re
import threading
from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel, Field

from .terminology import Term, Terminology, Use

# Dependency: version 2 of WHO's ICD-API as deployed locally, which asks for no login
# (https://icd.who.int/docs/icd-api/APIDoc-Version2/).
API = "v2"
URI = "http://id.who.int/icd/entity"
# Dependency: ICD-11's license asks for its name, codes, titles and URIs wherever its
# content is kept, and for fields that aren't WHO's to be told apart (1.2.2 to 1.2.5).
NOTICE = (
    "International Classification of Diseases, Eleventh Revision (ICD-11), World Health "
    + "Organization (WHO) 2019 https://icd.who.int/browse11. Licensed under the Creative "
    + "Commons Attribution-NoDerivatives 3.0 IGO licence (CC BY-ND 3.0 IGO). The layout "
    + "of this file, what use a term is said to have and the terms said to be derived "
    + "don't originate from WHO."
)
_CODED = "mms"
_AT_ONCE = 16

# Dependency: how ICD-11 writes its terms. What isn't translated is told to be in the
# language asked for, a term of nothing narrower ends in NOS, and an abbreviation has what
# it stands for in brackets, as in "COPD - [chronic obstructive pulmonary disease]".
_UNTRANSLATED = "[No translation available]"
_UNSPECIFIED = re.compile(
    r",? (NOS|UNS|unspecified|ospecificera(d|t|de))$", re.IGNORECASE
)
_EXPANDED = re.compile(r"(.+?)(?: [-–])? \[(.+?)\](.*)")


class Text(BaseModel):
    language: str = Field(alias="@language")
    value: str = Field(alias="@value")


class Labelled(BaseModel):
    label: Text
    deprecated: bool = False


class Entity(BaseModel):
    """An entity as the API answers with it, but for what isn't read."""

    uri: str = Field(alias="@id")
    title: Text
    full: Text | None = Field(None, alias="fullySpecifiedName")
    synonym: list[Labelled] = []
    child: list[str] = []
    release: str | None = Field(None, alias="releaseId")


class _Coded(BaseModel):
    code: str = ""


def read(
    url: str,
    languages: Sequence[str],
    release: str | None = None,
    root: str | None = None,
    without: Collection[str] = (),
) -> Terminology:
    """The foundation, or the entity numbered `root` and what is a kind of it, in the
    release given or else the one the API answers with, but for the entities numbered in
    `without` and what is a kind of nothing else. An entity's title is its preferred
    term, its synonyms and fully specified name are accepted ones, and its code is that of
    ICD-11 MMS, where it has one. Makes a request for each entity and language, and one
    for its code, several at once. Raises a ValueError when the API answers with anything
    but what is asked for."""
    if not languages:
        raise ValueError("no language to read the terms in")
    api = _Api(url)
    if release is None:
        release = _entity(api, "", languages[0], None).release
        if release is None:
            raise ValueError(f"{url} doesn't say which release it answers with")
    top = root or ""
    for language in languages:
        # Accommodating for: a language the API wasn't deployed with, answered in another.
        if (told := _entity(api, top, language, release).title.language) != language:
            raise ValueError(f"{url} answers in {told} when asked for {language}")
    parents: dict[str, set[str]] = {top: set()}
    terms: list[Term] = []
    met: set[str] = set()

    def described(entity: str) -> tuple[list[str], list[Term]]:
        return _described(api, entity, languages, release)

    with ThreadPoolExecutor(_AT_ONCE) as pool:
        left: list[str] = [top]
        while left:
            found = pool.map(described, left)
            level: list[str] = left
            left = []
            for entity, (children, told) in zip(level, found, strict=True):
                terms += told
                for child in children:
                    if child in without:
                        met.add(child)
                        continue
                    if child not in parents:
                        parents[child] = set()
                        left.append(child)
                    parents[child].add(entity)
    if strays := set(without) - met:
        raise ValueError(f"nothing is of the kind {min(strays)} to leave out")
    return Terminology(
        "icd11",
        "foundation",
        release,
        f"{URI}/",
        NOTICE,
        top,
        {e: tuple(sorted(ps)) for e, ps in parents.items()},
        tuple(terms),
    )


def _described(
    api: "_Api", entity: str, languages: Sequence[str], release: str
) -> tuple[list[str], list[Term]]:
    children: list[str] = []
    terms: list[Term] = []
    for language in languages:
        read = _entity(api, entity, language, release)
        children = [_number(uri) for uri in read.child]
        uses: list[tuple[Use, Text]] = [("preferred", read.title)]
        uses.extend(("accepted", s.label) for s in read.synonym if not s.deprecated)
        if read.full is not None:
            uses.append(("accepted", read.full))
        for use, text in uses:
            kept = " ".join(text.value.split())
            tongue = text.language
            if kept.endswith(_UNTRANSLATED):
                kept, tongue = kept.removesuffix(_UNTRANSLATED).rstrip(), "en"
            terms.append(Term(entity, tongue, use, kept))
            terms += [Term(entity, tongue, "derived", d) for d in derived(kept)]
    if code := _code(api, entity, release):
        terms.append(Term(entity, "", "code", code))
    return children, terms


def derived(term: str) -> frozenset[str]:
    """What the term is written as outside ICD-11, unless as it stands."""
    found = {term}
    if expanded := _EXPANDED.fullmatch(term):
        short, long, rest = expanded.groups()
        found = {short + rest}
        # Scope: only a term that starts with the abbreviation, as what comes before it
        # belongs to both: "complication of IUD - [intrauterine device]".
        if all(word != word.lower() or word.isdigit() for word in short.split()):
            found.add(long + rest)
    return frozenset(_UNSPECIFIED.sub("", f) for f in found) - {term}


def _entity(api: "_Api", entity: str, language: str, release: str | None) -> Entity:
    path = f"/icd/entity/{entity}".rstrip("/")
    if release is not None:
        path += "?" + urlencode({"releaseId": release})
    answer = api.get(path, language)
    if answer is None:
        raise ValueError(f"{api.url}{path} isn't found")
    read = Entity.model_validate_json(answer)
    if _number(read.uri) != entity:
        raise ValueError(f"{api.url}{path} answers with {read.uri}")
    return read


def _code(api: "_Api", entity: str, release: str) -> str:
    if not entity:
        return ""
    # Accommodating for: an entity that MMS leaves out, not found there.
    answer = api.get(f"/icd/release/11/{release}/{_CODED}/{entity}", "en")
    return "" if answer is None else _Coded.model_validate_json(answer).code


def _number(uri: str) -> str:
    if uri != URI and not uri.startswith(f"{URI}/"):
        raise ValueError(f"{uri} isn't an entity of the foundation")
    return uri.removeprefix(URI).removeprefix("/")


class _Api:
    """Keeps a connection open for each thread, as an import makes some hundred thousand
    requests."""

    def __init__(self, url: str) -> None:
        at = urlsplit(url)
        if at.scheme != "http" or at.hostname is None:
            raise ValueError(f"{url} isn't an http:// address")
        self.url: str = url.rstrip("/")
        self._host: str = at.hostname
        self._port: int = at.port or 80
        self._path: str = at.path.rstrip("/")
        self._held: threading.local = threading.local()

    def get(self, path: str, language: str) -> bytes | None:
        held: http.client.HTTPConnection | None = getattr(self._held, "to", None)
        if held is None:
            held = http.client.HTTPConnection(self._host, self._port, timeout=60)
            self._held.to = held
        headers = {
            "Accept": "application/json",
            "Accept-Language": language,
            "API-Version": API,
        }
        held.request("GET", self._path + path, headers=headers)
        with held.getresponse() as answer:
            body = answer.read()
        if answer.status == http.client.NOT_FOUND:
            return None
        if answer.status != http.client.OK:
            raise ValueError(f"{self.url}{path} answers {answer.status}")
        if not body.lstrip().startswith(b"{"):
            raise ValueError(
                f"{self.url}{path} answers with {json.dumps(str(body[:80]))}"
            )
        return body

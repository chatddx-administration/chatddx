import json
import lzma
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal, NamedTuple, Self, cast, get_args

from chatddx.factors.base import sha256_digest

FORMAT = "chatddx.terminology/1"
BUNDLED = Path(__file__).with_name("icd11-2026-01.terminology.xz")

type Use = Literal["name", "code", "preferred", "accepted", "derived"]
_USES = frozenset(get_args(Use.__value__))
_LOOKED_UP = frozenset[Use](("preferred", "accepted", "derived"))
_WORD = re.compile(r"\w+")
# Policy: British and American spelling are one, as haemorrhage and tumour are.
_BRITISH = ((re.compile("ae|oe"), "e"), (re.compile(r"our(?=s?\b)"), "or"))


class Term(NamedTuple):
    concept: str
    language: str
    use: Use
    text: str


def normalized(text: str) -> str:
    """The text's words as they are looked up: in one Unicode form, without case, in
    American spelling, and with one space for whatever is between them."""
    words = " ".join(_WORD.findall(unicodedata.normalize("NFKC", text).casefold()))
    for british, american in _BRITISH:
        words = british.sub(american, words)
    return words


@dataclass(frozen=True)
class Terminology:
    """One release of a source's concepts, by code, each with its parents' codes, and
    their terms. A concept's `name` and `code`, the source's own for it, aren't looked up; a
    `derived` term is ours, read out of one of the source's.
    Its URI is `uri` and its code here, and `notice` is what the source's license asks to
    go wherever its content does."""

    source: str
    edition: str
    release: str
    uri: str
    notice: str
    root: str
    concepts: dict[str, tuple[str, ...]]
    terms: tuple[Term, ...]

    def __post_init__(self) -> None:
        if self.root not in self.concepts:
            raise ValueError(f"the root {self.root} isn't among the concepts")
        known = self.concepts.keys()
        if strays := {p for ps in self.concepts.values() for p in ps} - known:
            raise ValueError(f"parents that aren't concepts: {_some(strays)}")
        if strays := {t.concept for t in self.terms} - known:
            raise ValueError(f"terms of what aren't concepts: {_some(strays)}")

    @cached_property
    def content(self) -> bytes:
        """The release as it is kept, the same bytes from the same release, whatever
        order it was read in."""
        head = {
            "format": FORMAT,
            "source": self.source,
            "edition": self.edition,
            "release": self.release,
            "uri": self.uri,
            "notice": self.notice,
            "root": self.root,
        }
        lines = [json.dumps(head, ensure_ascii=False)]
        lines += [
            "\t".join(("c", code, *sorted(set(parents))))
            for code, parents in sorted(self.concepts.items())
        ]
        lines += ["\t".join(("t", *t)) for t in sorted(set(self.terms))]
        return ("\n".join(lines) + "\n").encode()

    @property
    def digest(self) -> str:
        return sha256_digest(self.content)

    def write(self, path: Path) -> None:
        """Compresses it when the path ends in .xz, which the digest is the same for."""
        content = self.content
        if path.suffix == ".xz":
            content = lzma.compress(content, preset=9 | lzma.PRESET_EXTREME)
        _ = path.write_bytes(content)

    @classmethod
    def load(cls, path: Path, digest: str | None = None) -> Self:
        """Reads the file whole. Raises a ValueError when it isn't a terminology, or
        isn't the one of the digest given."""
        content = path.read_bytes()
        if path.suffix == ".xz":
            try:
                content = lzma.decompress(content)
            except lzma.LZMAError as e:
                raise ValueError(f"{path} doesn't decompress: {e}") from None
        if digest is not None and (held := sha256_digest(content)) != digest:
            raise ValueError(f"{path} is {held}, not {digest}")
        lines = content.decode().removesuffix("\n").split("\n")
        try:
            head = cast(dict[str, str], json.loads(lines[0]))
            if head["format"] != FORMAT:
                raise ValueError(head["format"])
        except (ValueError, KeyError, TypeError) as e:
            raise ValueError(f"{path} isn't a {FORMAT} file: {e}") from None
        concepts: dict[str, tuple[str, ...]] = {}
        terms: list[Term] = []
        for n, line in enumerate(lines[1:], 2):
            match line.split("\t"):
                case ["c", code, *parents]:
                    concepts[code] = tuple(parents)
                case ["t", concept, language, use, text] if use in _USES:
                    terms.append(Term(concept, language, cast(Use, use), text))
                case _:
                    raise ValueError(f"{path}:{n} is neither a concept nor a term")
        return cls(
            head["source"],
            head["edition"],
            head["release"],
            head["uri"],
            head["notice"],
            head["root"],
            concepts,
            tuple(terms),
        )

    def named(self, text: str) -> frozenset[str]:
        """The concepts with a term of the same words, in any language: none, one, or
        several where the term is ambiguous. The first call reads every term."""
        return self.words.get(normalized(text), frozenset())

    def name(self, code: str) -> str:
        """What the release calls the concept, in English where it does; its code where
        it calls it nothing. The first call reads every term."""
        return self._names.get(code, code)

    def ancestors(self, code: str) -> frozenset[str]:
        """The concept, its parents, theirs and so on, the root included. Raises a
        KeyError for a code the release doesn't have."""
        found = {code}
        left = [code]
        while left:
            new = set(self.concepts[left.pop()]) - found
            found |= new
            left += new
        return frozenset(found)

    def relatedness(self, target: str, other: str) -> float:
        """1 when the other is the target or a kind of it, else how much of the two's
        ancestors they share, 0 when it is the root alone. Raises a KeyError for a code
        the release doesn't have."""
        others = self.ancestors(other)
        if target in others:
            return 1.0
        ours = self.ancestors(target) - {self.root}
        theirs = others - {self.root}
        return 2 * len(ours & theirs) / ((len(ours) + len(theirs)) or 1)

    @cached_property
    def words(self) -> dict[str, frozenset[str]]:
        """The concepts of each term looked up, by its words as normalized."""
        found: dict[str, set[str]] = {}
        for words, concept in self._looked_up():
            found.setdefault(words, set()).add(concept)
        return {words: frozenset(concepts) for words, concepts in found.items()}

    @cached_property
    def _names(self) -> dict[str, str]:
        called = [t for t in self.terms if t.use in ("name", "preferred") and t.text]
        called.sort(key=lambda t: (t.language == "en", t.use == "preferred", t.text))
        return {t.concept: t.text for t in called}

    def _looked_up(self) -> Iterator[tuple[str, str]]:
        for term in self.terms:
            if term.use in _LOOKED_UP and (words := normalized(term.text)):
                yield words, term.concept


def _some(codes: set[str]) -> str:
    shown = ", ".join(sorted(codes)[:5])
    return shown if len(codes) <= 5 else f"{shown} and {len(codes) - 5} more"

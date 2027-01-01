import argparse
import getpass
import json
import logging
import signal
import subprocess
import sys
import threading
import zipfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from http.client import HTTPException
from pathlib import Path
from types import FrameType
from typing import Any, cast

import psycopg
import uvicorn
from fastapi import FastAPI
from pydantic import ValidationError

from chatddx import locale, settings
from chatddx.api.app import app
from chatddx.bench import Bench
from chatddx.bench.handles import broken
from chatddx.curation import (
    collect,
    load_cases,
    merge,
    plan_factors,
    provision,
    repair,
    sync,
    wipe,
)
from chatddx.curation.export import FORMAT, Holding
from chatddx.factors.base import Fingerprint, canonical_bytes, resolve
from chatddx.factors.request import Skeleton
from chatddx.factors.trial import Trial
from chatddx.facts import BUNDLED, LEVELS, Facts
from chatddx.fake_vllm.script import Script
from chatddx.fake_vllm.served import RELEASES
from chatddx.fake_vllm.server import run, run_all
from chatddx.identity import ARCHIVE, Role
from chatddx.importers.o11n import (
    Imported,
    checked,
    endpoints_toml,
    engines_toml,
    imported,
    read,
)
from chatddx.inventory import DirectorySource, Inventory, World, check
from chatddx.ledger import RunStarted
from chatddx.portal.app import app as portal
from chatddx.portal.assets import Assets
from chatddx.repl.loop import HISTORY, loop
from chatddx.repl.shell import Repl, console
from chatddx.rig import rig
from chatddx.runner import Online, Refused, outcome
from chatddx.runner.unread import End, Held, unread
from chatddx.scorers.patterns import Pattern
from chatddx.scripted import (
    RUNS,
    composed as composed_scripted,
    fake_at,
    ran_before,
    review as review_scripted,
    run as run_scripted,
    scripted_runs,
)
from chatddx.store import Rows
from chatddx.store.migrate import TOP_TIER, migrate, pending
from chatddx.store.people import People
from chatddx.store.store import Connection, Store
from chatddx.terminologies import BUNDLED as TERMINOLOGY, Terminology, icd11, snomed
from chatddx.terminologies.asking import Failing, asking, cleared
from chatddx.terminologies.coding import PROMPTS
from chatddx.terminologies.counting import Listing, Targets, counted, stored
from chatddx.terminologies.likeness import Likeness
from chatddx.terminologies.trial import Card, Coder, agreement, hidden, keyed, texts
from chatddx.worker import Worker


def _migrate(args: argparse.Namespace) -> None:
    tier = int(args.tier)
    with psycopg.connect(settings.database(admin=True)) as conn:
        if args.dry_run:
            names = [m.name for m in pending(conn, tier)]
        else:
            names = migrate(conn, tier)
    verb = "would apply" if args.dry_run else "applied"
    for name in names:
        print(f"{verb} {name}")
    if not names:
        print(f"nothing to apply up to tier {tier}")


def _person_add(args: argparse.Namespace) -> None:
    with psycopg.connect(settings.database()) as conn:
        person = People(conn).add(args.login, args.name, map(Role, args.role))
    print(f"added {person.login} (id {person.id})")


def _person_password(args: argparse.Namespace) -> None:
    password = getpass.getpass(f"new password for {args.login}: ")
    if not password:
        raise SystemExit("a password can't be empty")
    if getpass.getpass("again: ") != password:
        raise SystemExit("passwords don't match")
    with psycopg.connect(settings.database()) as conn:
        people = People(conn)
        person = people.find(args.login)
        if person is None:
            raise SystemExit(f"no person with login {args.login!r}")
        people.set_password(person.id, password)
    print(f"password set for {args.login}")


def _group_add(args: argparse.Namespace) -> None:
    with psycopg.connect(settings.database()) as conn:
        group = People(conn).add_group(args.name)
    print(f"added group {group.name}")


def _group_join(args: argparse.Namespace) -> None:
    _members(args, "joined")


def _group_leave(args: argparse.Namespace) -> None:
    _members(args, "left")


def _members(args: argparse.Namespace, done: str) -> None:
    with psycopg.connect(settings.database()) as conn:
        people = People(conn)
        group = people.find_group(args.name)
        if group is None:
            raise SystemExit(f"no group {args.name!r}: chatddx group add adds it")
        for login in args.login:
            person = people.find(login)
            if person is None:
                raise SystemExit(f"no person with login {login!r}")
            if done == "joined":
                people.join(group.id, person.id)
            else:
                people.leave(group.id, person.id)
            print(f"{group.name}: {login} {done}")


# Policy: a World's data set is where the World itself doesn't read it; sync-archive's by
# default.
DATA = "_data"


def _world(command: str, path: Path | None) -> World:
    path = path or settings.world()
    if path is None:
        raise SystemExit(f"{command}: give a World with --world DIR or CHATDDX_WORLD")
    try:
        return World.load(path)
    except LookupError as e:
        raise SystemExit(f"{command}: {e}") from None


def _held(command: str, world: World, conn: Connection) -> None:
    if found := broken(Rows(conn), world.inventory):
        raise SystemExit(
            f"{command}: {world.path}, as loaded:\n"
            + "\n".join(f"  {f}" for f in found)
        )


def _sync_archive(args: argparse.Namespace) -> None:
    world = _world("sync-archive", args.world)
    data: Path = args.data or world.path / DATA
    if not data.is_dir():
        raise SystemExit(
            f"sync-archive: {world.path} has no {DATA}/: give a data set with --data DIR"
        )
    try:
        facts = Facts.load(BUNDLED, *world.facts, *(args.facts or ()))
        plan = plan_factors(data, facts, rig(), world)
        cases = load_cases(data)
    except ValueError as e:
        raise SystemExit(f"sync-archive: {e}") from None
    try:
        source = world.inventory.source(args.source, DirectorySource)
    except LookupError as e:
        raise SystemExit(f"sync-archive: {world.path}: {e}") from None
    if not set(cases) & set(source.ids()):
        raise SystemExit(
            f"sync-archive: none of the data's {len(cases)} cases is in source "
            + f"{source.name!r} of {world.path}"
        )
    with psycopg.connect(settings.database()) as conn, conn.transaction():
        lines = sync(conn, plan, cases, source)
        _held("sync-archive, refused and nothing written", world, conn)
    findings = check(world.inventory, plan.registry.get)
    lines += [f"[world {f.level}] {f.subject}: {f.code}: {f.message}" for f in findings]
    n, m = len(findings), len(world.inventory.endpoints)
    lines.append(
        f"[world] {n} finding{'' if n == 1 else 's'} in {m} endpoint"
        + f"{'' if m == 1 else 's'} of {world.path}"
    )
    for line in lines:
        print(line)


def _person_provision(args: argparse.Namespace) -> None:
    if args.login == ARCHIVE:
        raise SystemExit(
            f"person provision: {ARCHIVE!r} holds what is provisioned; it isn't "
            + "provisioned"
        )
    lines: list[str] = []
    with psycopg.connect(settings.database()) as conn, conn.transaction():
        people = People(conn)
        if people.find(ARCHIVE) is None:
            raise SystemExit(
                f"person provision: no {ARCHIVE!r} yet; sync-archive loads it"
            )
        user = people.find(args.login)
        if user is None:
            user = people.add(args.login, args.name or args.login)
            lines.append(f"[person] {args.login}: added")
        lines += provision(conn, user)
    for line in lines:
        print(line)


def _repair_data(args: argparse.Namespace) -> None:
    world = _world("repair-data", args.world)
    try:
        source = world.inventory.source(args.source, DirectorySource)
    except LookupError as e:
        raise SystemExit(f"repair-data: {world.path}: {e}") from None
    with psycopg.connect(settings.database()) as conn:
        archive = People(conn).find(ARCHIVE)
        if archive is None:
            raise SystemExit(f"repair-data: no {ARCHIVE!r} yet; sync-archive loads it")
        lines = repair(conn, source, archive, dry=args.dry_run)
    for line in lines:
        print(line)


def _wipe_data(args: argparse.Namespace) -> None:
    if args.user == ARCHIVE:
        raise SystemExit(
            f"wipe-data: {ARCHIVE!r} holds what sync-archive loads; it isn't wiped"
        )
    with psycopg.connect(settings.database()) as conn:
        user = People(conn).find(args.user)
        if user is None:
            raise SystemExit(f"wipe-data: no person with login {args.user!r}")
        lines = wipe(conn, user)
    for line in lines:
        print(line)


def _export_data(args: argparse.Namespace) -> None:
    merging = args.data or args.case or args.dry_run
    if args.json and (merging or args.source):
        raise SystemExit(
            "export-data: --json prints what the store holds and writes no files; "
            + "--from, --data, --case and --dry-run are the merge's"
        )
    if (args.user is None) == (args.source is None):
        raise SystemExit(
            "export-data: give a person's login, or --from what export-data --json "
            + "printed"
        )
    if args.user == ARCHIVE:
        raise SystemExit(
            f"export-data: {ARCHIVE!r} is what is exported into; it isn't exported"
        )
    data = None if args.json else _exported_into(args.world, args.data)
    if args.source is not None:
        holding = _holding(args.source)
    else:
        with psycopg.connect(settings.database()) as conn:
            user = People(conn).find(args.user)
            if user is None:
                raise SystemExit(f"export-data: no person with login {args.user!r}")
            try:
                holding = collect(conn, user)
            except ValueError as e:
                raise SystemExit(f"export-data: {e}") from None
    if data is None:
        print(holding.model_dump_json(indent=2))
        return
    try:
        lines = merge(holding, data, args.case or (), dry=args.dry_run)
    except ValueError as e:
        raise SystemExit(f"export-data: {e}") from None
    for line in lines:
        print(line)


def _exported_into(world: Path | None, data: Path | None) -> Path:
    if data is None:
        found = _world("export-data", world)
        data = found.path / DATA
        if not data.is_dir():
            raise SystemExit(
                f"export-data: {found.path} has no {DATA}/: give a data set with "
                + "--data DIR"
            )
    if not data.is_dir():
        raise SystemExit(f"export-data: {data} is no directory")
    return data


def _holding(source: str) -> Holding:
    where = "stdin" if source == "-" else source
    try:
        raw: Any = json.loads(
            sys.stdin.read() if source == "-" else Path(source).read_text()
        )
    except (OSError, json.JSONDecodeError) as e:
        raise SystemExit(f"export-data: {where}: {e}") from None
    version: Any = (
        cast(dict[str, Any], raw).get("version") if isinstance(raw, dict) else None
    )
    if version != FORMAT:
        raise SystemExit(
            f"export-data: {where} is no export of format {FORMAT}, which this "
            + f"chatddx reads, but of {version}: export with a chatddx of its revision"
        )
    try:
        return Holding.model_validate(raw)
    except ValidationError as e:
        raise SystemExit(f"export-data: {where}: {e}") from None


def _import_engine(args: argparse.Namespace) -> None:
    try:
        imports: list[Imported] = []
        for source in args.reports:
            report = read(source)
            imports += [
                imported(report, server)
                for server in report["servers"]
                if not args.server or server in args.server
            ]
        if missing := sorted(set(args.server or ()) - {i.server for i in imports}):
            raise LookupError(f"no report has a server {', '.join(missing)}")
        engines, endpoints = engines_toml(imports), endpoints_toml(imports)
        found = checked(imports)
    except (OSError, LookupError, ValueError) as e:
        raise SystemExit(f"import-engine: {e}") from None
    for i in imports:
        for f in i.findings:
            print(
                f"[import {f.level}] {i.name}: {f.code}: {f.message}", file=sys.stderr
            )
    for f in found:
        print(
            f"[inventory {f.level}] {f.subject}: {f.code}: {f.message}",
            file=sys.stderr,
        )
    written = f"# Written by `{' '.join(['chatddx import-engine', *args.reports])}`.\n"
    _ = args.engines.write_text(
        written
        + "# The models and engines its hosts serve; import again rather than edit.\n"
        + f"# Where they're served: {args.endpoints.name}.\n\n"
        + engines
    )
    _ = args.endpoints.write_text(
        written
        + f"# Where the engines in {args.engines.name} are served, and where their hosts\n"
        + "# keep what they pin; import again rather than edit. A World inventory\n"
        + "# includes it.\n\n"
        + endpoints
    )
    for i in imports:
        print(f"[import] {i.name}: engine {i.engine.digest} at {i.endpoint.url}")


def _import_snomed(args: argparse.Namespace) -> None:
    try:
        read = snomed.read(args.packages, args.root, args.language or ())
        read.write(args.to)
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        raise SystemExit(f"import-snomed: {e}") from None
    _imported(read, args.to)


def _import_icd11(args: argparse.Namespace) -> None:
    try:
        read = icd11.read(
            args.url, args.language, args.release, args.root, args.without or ()
        )
        read.write(args.to)
    except (OSError, HTTPException, ValueError) as e:
        raise SystemExit(f"import-icd11: {e}") from None
    _imported(read, args.to)


def _imported(read: Terminology, to: Path) -> None:
    print(
        f"[import] {read.edition} {read.release}: {len(read.concepts)} concepts, "
        + f"{len(read.terms)} terms, {read.digest} in {to}"
    )


def _count_lookups(args: argparse.Namespace) -> None:
    try:
        terminology = Terminology.load(args.terminology)
    except (OSError, ValueError) as e:
        raise SystemExit(f"count-lookups: {e}") from None
    with psycopg.connect(settings.database()) as conn:
        held = stored(Store(conn), args.lines)
    print(
        f"[count] {held.runs} runs with a score, {held.unscored} without one left out"
    )
    unread = sum(held.unread.values())
    print(
        f"[count] {held.read + unread} answers: {held.read} read, {held.lined} of them in "
        + f"lines of text and left out; {unread} don't read"
    )
    for (went, status), n in held.unread.items():
        at = "without an HTTP status" if status is None else f"at HTTP {status}"
        print(f"[count]   {n} {went}, {at}")
    if not held.listings:
        raise SystemExit("count-lookups: no answer lists a diagnosis to look up")
    found = counted(terminology, held.listings, _looked_up)
    print(
        f"[count] targets: {found.patterns} patterns, {found.guessed} of them stood in "
        + "for by a likely concept, the rest by one looked up"
    )
    print(
        f"[count] {found.texts} diagnoses in the answers, {found.distinct} distinct: "
        + f"{found.known} known, {found.ambiguous} of several concepts, "
        + f"{found.distinct - found.known - found.ambiguous} unknown; {found.late} first "
        + "seen in the later half of the runs"
    )
    for metric, tally in found.by_metric.items():
        print(
            f"[count] for {metric}: {tally.queued} to ask a person about, {tally.late} "
            + f"of them first seen in the later half of the runs, for {tally.seen} of "
            + f"the diagnoses; {tally.assumed} assumed"
        )


def _count_unread(_: argparse.Namespace) -> None:
    with psycopg.connect(settings.database()) as conn:
        found = unread(Store(conn))
    if not found:
        raise SystemExit("count-unread: no finished run has a score")
    why: Counter[tuple[End, Held]] = Counter()
    for tally in found.values():
        why.update(tally.why)
    answers = sum(t.answers for t in found.values())
    print(f"[count] {answers} answers in scored runs, {why.total()} don't read")
    _why(why)
    for asked, tally in sorted(
        found.items(), key=lambda f: (-f[1].why.total(), f[0].model, f[0].contract)
    ):
        limit = "no token limit" if asked.limit is None else f"{asked.limit} tokens"
        print(
            f"[count] {asked.model}, {asked.contract}, {limit}: {tally.why.total()} of "
            + f"{tally.answers} don't read"
        )
        _why(tally.why)


def _why(why: Mapping[tuple[End, Held], int]) -> None:
    for (end, held), n in sorted(why.items(), key=lambda w: (-w[1], w[0])):
        print(f"[count]   {n} {end}: {held}")


def _looked_up(done: int, of: int) -> None:
    _progress("[count] looked up", done, of)


def _progress(what: str, done: int, of: int) -> None:
    if done % 100 == 0 or done == of or (done < 100 and done % 10 == 0):
        end = "\n" if done == of else ""
        print(f"\r{what} {done} of {of}", end=end, file=sys.stderr, flush=True)


def _try_coding(args: argparse.Namespace) -> None:
    one, other = args.endpoint
    if one == other:
        raise SystemExit("try-coding: give two endpoints, of different models")
    if len(args.reasoning) > 2:
        raise SystemExit("try-coding: give --reasoning one level, or one an endpoint")
    if args.check and not args.texts:
        raise SystemExit("try-coding: --check is of texts, and --texts 0 draws none")
    if args.check and not sys.stdin.isatty():
        raise SystemExit("try-coding: --check asks a person, so run it at a terminal")
    efforts = dict(zip((one, other), args.reasoning * 2, strict=False))
    world = _world("try-coding", args.world)
    terminology = Terminology.load(TERMINOLOGY)
    try:
        with psycopg.connect(settings.database()) as conn:
            _held("try-coding", world, conn)
            store = Store(conn)
            facts = Facts.load(BUNDLED, *world.facts)
            listings = stored(store).listings
            sendable = cleared(world.inventory, store.get, args.endpoint, listings)
            coders = tuple(
                Coder(
                    name,
                    asking(world.inventory, store.get, facts, name, efforts[name]),
                    world.inventory.endpoint(name).capacity,
                )
                for name in args.endpoint
            )
        if len(sendable) < len(listings):
            print(
                f"[trial] {len(listings) - len(sendable)} of {len(listings)} lists of "
                + "diagnoses left out: not both endpoints are cleared for their source"
            )
        _coding((coders[0], coders[1]), terminology, sendable, args)
    except (Refused, Failing, ValueError) as e:
        raise SystemExit(f"try-coding: {e}") from None
    except KeyboardInterrupt:
        raise SystemExit("try-coding: stopped; nothing is kept") from None


def _coding(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    listings: Sequence[Listing],
    args: argparse.Namespace,
) -> None:
    prompts = Fingerprint.of(canonical_bytes(list(PROMPTS)))
    print(
        f"[trial] {coders[0].name} and {coders[1].name}, reasoning "
        + f"{' and '.join(args.reasoning)}, "
        + f"{terminology.source} {terminology.release}, prompts {prompts.hex[:12]}"
    )
    likeness = Likeness(terminology)
    if args.synonyms:
        _coding_key(coders, terminology, listings, likeness, args.synonyms)
    if args.texts:
        _coding_texts(coders, terminology, listings, likeness, args)


def _coding_key(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    listings: Sequence[Listing],
    likeness: Likeness,
    count: int,
) -> None:
    wanted = Targets(terminology, likeness)
    targets = [
        wanted.of(p) for p in sorted({p for held in listings for p in held.patterns})
    ]
    synonyms, without = hidden(terminology, targets, count)
    key = keyed(
        coders,
        terminology,
        synonyms,
        targets,
        Likeness(without),
        partial(_answered, "[key]"),
    )
    print(
        f"[key] {key.synonyms} synonyms hidden, the right concept on the shortlist of "
        + f"{key.listed}"
    )
    for coder in coders:
        right, near, none, unread = (
            n.get(coder.name, 0) for n in (key.right, key.near, key.none, key.unread)
        )
        wrong = key.synonyms - right - near - none - unread
        print(
            f"[key]   {coder.name}: {right} right, {near} broader, narrower or among "
            + f"others, {wrong} wrong, {none} none picked, {unread} don't read"
        )
    print(
        f"[key]   both picked the same for {key.agreed}: {key.agreed_right} right, "
        + f"{key.agreed_near} broader, narrower or among others, "
        + f"{len(key.mistaken)} wrong"
    )
    print(
        f"[key]   of those, {key.credited} would be credited with a target they aren't, "
        + f"{key.missed} would miss one they are"
    )
    for what, mistakes in (
        ("both wrong", key.mistaken),
        ("not on the shortlist", key.unlisted),
    ):
        for text, concept, picks in mistakes:
            picked = f", both picked {'; '.join(picks)}" if picks else ""
            print(f"[key]   {what}: {text!r} is {concept}{picked}")


def _coding_texts(
    coders: tuple[Coder, Coder],
    terminology: Terminology,
    listings: Sequence[Listing],
    likeness: Likeness,
    args: argparse.Namespace,
) -> None:
    found = agreement(
        coders,
        terminology,
        texts(terminology, listings),
        listings,
        args.texts,
        likeness,
        partial(_answered, "[texts]"),
    )
    print(
        f"[texts] {found.drawn} drawn at random of {found.unknown} that {terminology.source} "
        + "doesn't know"
    )
    print(f"[texts]   {found.same} both picked the same")
    print(f"[texts]   {found.none} both picked none")
    print(f"[texts]   {found.kin} one's pick is a kind of the other's")
    print(f"[texts]   {found.one} only one picked any")
    print(f"[texts]   {found.apart} picked apart")
    print(f"[texts]   {found.unread} one of them doesn't read")
    print(
        f"[texts] {found.deciding} picked differently where it decides whether an answer "
        + "names the diagnosis"
    )
    print(
        f"[texts] of the {found.same + found.none} picked the same, {found.by_pattern} "
        + f"match a target's pattern and aren't it by concept, {found.by_concept} the "
        + "other way around"
    )
    if args.check:
        _checked(coders, found.cards)


def _answered(what: str, done: Mapping[str, int], of: int) -> None:
    if (sofar := sum(done.values())) % 10 == 0 or sofar == of * len(done):
        each = ", ".join(f"{name} {n}" for name, n in done.items())
        end = "\n" if sofar == of * len(done) else ""
        print(
            f"\r{what} answered, of {of} each: {each}",
            end=end,
            file=sys.stderr,
            flush=True,
        )


def _checked(coders: tuple[Coder, Coder], cards: Sequence[Card]) -> None:
    print(
        f"[check] {len(cards)} texts, which are sensitive: don't paste what follows "
        + "till it says so. Say of each whether it names the diagnosis wanted, or a kind "
        + "of it: y, n, u for unsure, q to stop. Naming it along with its cause, or what "
        + "it leads to, is naming it, and how sure the writer is doesn't matter, unless "
        + "they rule it out. What the case calls for doesn't either."
    )
    answers: list[tuple[Card, bool]] = []
    unsure = 0
    for n, card in enumerate(cards, 1):
        wanted = " or ".join(Pattern(card.pattern).alternatives())
        said = _asked(
            f"\n{n} of {len(cards)}\n  wanted:  {_plain(wanted)}\n"
            + f"  written: {_plain(card.text)}\n  y/n/u/q? ",
            "ynuq",
        )
        if said == "q":
            break
        if said == "u":
            unsure += 1
        else:
            answers.append((card, said == "y"))
    off: Counter[str] = Counter()
    mistaken = [(c, yes) for c, yes in answers if c.named != (yes, yes)]
    if mistaken:
        print(
            f"\n[check] now the {len(mistaken)} where a model was wrong by you: what is "
            + "off? t the target it was looked up as, p what was picked, u unsure, q to "
            + "stop."
        )
    for n, (card, yes) in enumerate(mistaken, 1):
        picks = "".join(
            f"  {coder.name} picked: {_plain('; '.join(picked)) or 'none'}\n"
            for coder, picked in zip(coders, card.picked, strict=True)
        )
        said = _asked(
            f"\n{n} of {len(mistaken)}\n  written: {_plain(card.text)}\n"
            + f"  target:  {_plain('; '.join(card.target)) or 'none'}\n{picks}"
            + f"  you said it {'names' if yes else 'does not name'} it\n  t/p/u/q? ",
            "tpuq",
        )
        if said == "q":
            break
        off[said] += 1
    print("\n[check] from here on it is counts alone, to paste:")
    print(f"[check] {len(answers)} of {len(cards)} judged, {unsure} unsure")
    for what, disputed in (("told apart", True), ("told alike", False)):
        held = [(c, yes) for c, yes in answers if c.disputed == disputed]
        right = [
            ("the pattern", sum(c.found == yes for c, yes in held)),
            *(
                (coder.name, sum(c.named[i] == yes for c, yes in held))
                for i, coder in enumerate(coders)
            ),
        ]
        told = ", ".join(f"{who} right in {n}" for who, n in right)
        print(f"[check]   {len(held)} {what}: {told}")
    both = [(c, yes) for c, yes in answers if c.disputed and c.named[0] == c.named[1]]
    print(
        f"[check]   {len(both)} where both models stood against the pattern: the models "
        + f"right in {sum(c.named[0] == yes for c, yes in both)}"
    )
    print(
        f"[check]   where a model was wrong: the target off in {off['t']}, the pick in "
        + f"{off['p']}, unsure {off['u']}"
    )


def _asked(question: str, among: str) -> str:
    while True:
        try:
            said = input(question).strip().lower()
        except EOFError:
            return "q"
        if len(said) == 1 and said in among:
            return said
        question = f"  one of {', '.join(among)}? "


# Accommodating for a terminal, which would act on the control characters in a text.
def _plain(text: str) -> str:
    return "".join(c if c.isprintable() else " " for c in text)


def _repl(args: argparse.Namespace) -> None:
    world = _world("repl", args.world)
    with psycopg.connect(settings.database(), autocommit=True) as conn:
        _held("repl", world, conn)
        person = People(conn).find(args.login)
        if person is None:
            raise SystemExit(
                f"no person {args.login!r}: chatddx person provision {args.login} adds them"
            )
        bench = Bench(conn, person, world.inventory)
        if loop(Repl(bench, console()), args.history):
            raise SystemExit(1)


def _scripted_runs(args: argparse.Namespace) -> None:
    world = _world("scripted-runs", args.world)
    try:
        held = scripted_runs(world.path / RUNS)
    except ValueError as e:
        raise SystemExit(f"scripted-runs: {e}") from None
    if unknown := sorted(set(args.name) - {s.name for s in held}):
        raise SystemExit(
            f"scripted-runs: no scripted run {', '.join(unknown)} in {world.path}"
        )
    chosen = [s for s in held if not args.name or s.name in args.name]
    if not chosen:
        raise SystemExit(f"scripted-runs: {world.path} has no {RUNS}/*.toml")
    with psycopg.connect(settings.database(), autocommit=True) as conn:
        _held("scripted-runs", world, conn)
        person = People(conn).find(args.login)
        if person is None:
            raise SystemExit(
                f"no person {args.login!r}: chatddx person provision {args.login} adds them"
            )
        bench = Bench(conn, person, world.inventory)
        for scripted in chosen:
            try:
                before = None if args.again else ran_before(bench, scripted)
                started = before or run_scripted(bench, scripted)
            except OSError as e:
                raise SystemExit(
                    f"scripted-runs: {scripted.name}: {e}; scripted runs serve their "
                    + "own fakes, so chatddx fake-engines must not be running"
                ) from None
            except (LookupError, ValueError, Refused) as e:
                raise SystemExit(f"scripted-runs: {scripted.name}: {e}") from None
            said = "ran before as" if before else "ran as"
            print(
                f"[scripted run {scripted.name}] {_ran(bench, started)}, {said} run "
                + str(started.run)[:8]
            )


def _scripted_review(args: argparse.Namespace) -> None:
    world = _world("scripted-review", args.world)
    with psycopg.connect(settings.database(), autocommit=True) as conn:
        _held("scripted-review", world, conn)
        person = People(conn).find(args.login)
        if person is None:
            raise SystemExit(
                f"no person {args.login!r}: chatddx person provision {args.login} adds them"
            )
        bench = Bench(conn, person, world.inventory)
        try:
            case = bench.case_titled(args.case)[1]
            schema = bench.thread(args.schema, "expectation_schema")[0].digest
            made = review_scripted(
                bench,
                case,
                schema,
                gatherings=args.gatherings,
                versions=args.versions,
                seed=args.seed,
                days=args.days,
            )
        except OSError as e:
            raise SystemExit(
                f"scripted-review: {e}; scripted runs serve their own fakes, so "
                + "chatddx fake-engines must not be running"
            ) from None
        except (LookupError, ValueError, Refused) as e:
            raise SystemExit(f"scripted-review: {e}") from None
        print(
            f"[scripted review {args.case}] {made.gatherings} gatherings against "
            + f"{made.versions} versions of {args.login}'s expectation, "
            + f"{made.broken} broken and {made.unfinished} left unfinished"
        )
        for name, why in made.skipped.items():
            print(f"[scripted review {args.case}] left out {name}: {why}")


def _scripted_compose(args: argparse.Namespace) -> None:
    world = _world("scripted-compose", args.world)
    with psycopg.connect(settings.database(), autocommit=True) as conn:
        _held("scripted-compose", world, conn)
        person = People(conn).find(args.login)
        if person is None:
            raise SystemExit(
                f"no person {args.login!r}: chatddx person provision {args.login} adds them"
            )
        bench = Bench(conn, person, world.inventory)
        try:
            schema = bench.thread(args.schema, "expectation_schema")[0].digest
            made = composed_scripted(
                bench,
                schema,
                gatherings=args.gatherings,
                versions=args.versions,
                seed=args.seed,
                days=args.days,
            )
        except OSError as e:
            raise SystemExit(
                f"scripted-compose: {e}; scripted runs serve their own fakes, so "
                + "chatddx fake-engines must not be running"
            ) from None
        except (LookupError, ValueError, Refused) as e:
            raise SystemExit(f"scripted-compose: {e}") from None
        for name, sorts in made.gatherings.items():
            said = ", ".join(f"{n} {sort}" for sort, n in sorted(sorts.items()))
            print(
                f"[scripted compose {name}] {made.versions[name]} versions, "
                + f"gathered as {said or 'nothing'}"
            )
        print(
            f"[scripted compose] {made.broken} broken and {made.unfinished} left "
            + "unfinished"
        )
        for name, why in made.skipped.items():
            print(f"[scripted compose] left out {name}: {why}")


def _ran(bench: Bench, started: RunStarted) -> str:
    run = bench.store.run(started.run)
    trial = resolve(bench.store.get, started.trial, Trial)
    skeleton = resolve(bench.store.get, trial.skeleton, Skeleton)
    counted = Counter(outcome(skeleton, item)[0] for item in run.items)
    went = ", ".join(f"{n} {word}" for word, n in counted.items()) or "no items"
    if run.finished is None:
        went += ", unfinished"
    scored = len(bench.scores_of(started))
    return f"{bench.described(started)}: {went}, scored by {scored}"


def _serve(
    command: str,
    args: argparse.Namespace,
    made: Callable[[World, str], FastAPI],
) -> None:
    world = _world(command, args.world)
    bind: str = args.bind or settings.host()
    host, _, port = bind.rpartition(":")
    if not host or not port.isdigit():
        raise SystemExit(f"{command}: bind to HOST:PORT, not {bind!r}")
    with psycopg.connect(settings.database()) as conn:
        _held(command, world, conn)
    served = made(world, settings.database())
    uvicorn.run(
        served,
        host=host.strip("[]"),
        port=int(port),
        timeout_graceful_shutdown=int(settings.SERVE_GRACE.total_seconds()),
    )


def _api(args: argparse.Namespace) -> None:
    _serve("api", args, lambda w, c: app(w.inventory, c, probe=True))


def _portal(args: argparse.Namespace) -> None:
    _unbuilt("portal", "or CHATDDX_PORTAL_ASSETS")
    _serve("portal", args, lambda w, c: portal(w, c, probe=True))


def _run(args: argparse.Namespace) -> None:
    if not args.watch:
        _unbuilt("run", "or --watch")
    watching = _watching() if args.watch else None
    try:
        _serve("run", args, lambda w, c: portal(w, c, worker=True, probe=True))
    finally:
        if watching is not None:
            watching.terminate()
            _ = watching.wait()


def _unbuilt(command: str, otherwise: str) -> None:
    built = settings.portal_assets()
    if not Assets(built).built:
        print(
            f"{command}: nothing built in {built}: pnpm --dir frontend build, {otherwise}",
            file=sys.stderr,
        )


def _watching() -> subprocess.Popen[bytes]:
    frontend = str(settings.PROJECT_ROOT / "frontend")
    try:
        _ = subprocess.run(
            ["pnpm", "--dir", frontend, "install", "--frozen-lockfile"], check=True
        )
        return subprocess.Popen(["pnpm", "--dir", frontend, "run", "watch"])
    except FileNotFoundError:
        raise SystemExit("run: --watch builds with pnpm, which isn't on PATH") from None
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"run: pnpm install ended with {e.returncode}") from None


def _worker(args: argparse.Namespace) -> None:
    world = _world("worker", args.world)
    online = Online(world.inventory)
    with psycopg.connect(settings.database()) as conn:
        _held("worker", world, conn)
        online.start(Store(conn).get)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    worker = Worker(settings.database(), world.inventory, online=online)
    stopping = threading.Event()

    # Policy: as the repl's Ctrl-C, the first press ends the runs after the items under
    # way, the second hangs those up at once and the third kills.
    def stop(asked: int, _frame: FrameType | None) -> None:
        if not stopping.is_set():
            print(
                f"worker {worker.id}: stopping after the items under way "
                + "(Ctrl-C again hangs them up)"
            )
            stopping.set()
            worker.wake()
            return
        print(
            f"worker {worker.id}: hanging up the items under way (Ctrl-C again kills)"
        )
        worker.cut()
        _ = signal.signal(asked, signal.SIG_DFL)

    for asked in (signal.SIGTERM, signal.SIGINT):
        _ = signal.signal(asked, stop)
    print(f"worker {worker.id}: serving the queue for {world.path}")
    try:
        worker.serve(stopping)
    finally:
        online.stop()
    print(f"worker {worker.id}: stopped, and what it held is queued again")


def _openapi(_: argparse.Namespace) -> None:
    document = app(Inventory(), "").openapi()
    print(json.dumps(document, indent=2, ensure_ascii=False))


def _locale(args: argparse.Namespace) -> None:
    if args.localing == "check":
        locale.check()
    elif args.localing == "pending":
        locale.pending()
    else:
        locale.write(args.tag)


def _fake_vllm(args: argparse.Namespace) -> None:
    try:
        script = None if args.script is None else Script.load(args.script)
    except (OSError, ValueError) as e:
        raise SystemExit(f"fake-vllm: {e}") from None
    run(
        args.model,
        args.argv,
        delay=args.delay,
        runaway=args.runaway,
        script=script,
        release=args.release,
    )


def _fake_engines(args: argparse.Namespace) -> None:
    world = _world("fake-engines", args.world)
    with psycopg.connect(settings.database()) as conn:
        get = Store(conn).get
        try:
            served = [
                fake_at(world.inventory, get, name)
                for name in args.endpoint or world.inventory.endpoints
            ]
        except LookupError as e:
            raise SystemExit(f"fake-engines: {e}") from None
    run_all(served, delay=args.delay, runaway=args.runaway)


def _serving(parser: argparse.ArgumentParser, what: str) -> None:
    _ = parser.add_argument(
        "--world",
        type=Path,
        help=f"the World directory whose endpoints and vignettes {what} uses "
        + "(CHATDDX_WORLD)",
    )
    _ = parser.add_argument(
        "--bind", help=f"where to listen, as HOST:PORT ($HOST, else {settings.host()})"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="chatddx")
    commands = parser.add_subparsers(required=True)

    m = commands.add_parser("migrate", help="apply database migrations as DB_ADMIN")
    _ = m.add_argument(
        "--tier",
        type=int,
        choices=range(TOP_TIER + 1),
        default=TOP_TIER,
        help=f"apply migrations up to this tier (default {TOP_TIER})",
    )
    _ = m.add_argument(
        "--dry-run", action="store_true", help="list what would be applied"
    )
    m.set_defaults(run=_migrate)

    person = commands.add_parser("person", help="manage people as DB_USER")
    person_commands = person.add_subparsers(required=True)
    add = person_commands.add_parser("add", help="add a person")
    _ = add.add_argument("login")
    _ = add.add_argument("name")
    _ = add.add_argument(
        "--role", action="append", default=[], choices=[r.value for r in Role]
    )
    add.set_defaults(run=_person_add)
    password = person_commands.add_parser("password", help="set a person's password")
    _ = password.add_argument("login")
    password.set_defaults(run=_person_password)
    provisioning = person_commands.add_parser(
        "provision",
        help="share what the archive holds with a person and give them forks of what "
        + "they have none of, live or deleted",
    )
    _ = provisioning.add_argument("login", help="the person's, added when missing")
    _ = provisioning.add_argument(
        "--name", help="the name a person added is given (their login)"
    )
    provisioning.set_defaults(run=_person_provision)

    grouping = commands.add_parser(
        "group", help="manage groups, whose members see each other's work, as DB_USER"
    )
    group_commands = grouping.add_subparsers(required=True)
    group_add = group_commands.add_parser("add", help="add a group")
    _ = group_add.add_argument("name")
    group_add.set_defaults(run=_group_add)
    joining = group_commands.add_parser("join", help="make people members of a group")
    _ = joining.add_argument("name")
    _ = joining.add_argument("login", nargs="+")
    joining.set_defaults(run=_group_join)
    leaving = group_commands.add_parser("leave", help="take people out of a group")
    _ = leaving.add_argument("name")
    _ = leaving.add_argument("login", nargs="+")
    leaving.set_defaults(run=_group_leave)

    syncing = commands.add_parser(
        "sync-archive",
        help="write a data set into the archive, prune what it no longer holds, and "
        + "share what it holds with each person it is shared with",
    )
    _ = syncing.add_argument(
        "--world",
        type=Path,
        help="the World directory: its inventory.toml locates the vignettes and "
        + "endpoints, and its engines.toml and facts.toml are loaded with the data's "
        + "(CHATDDX_WORLD)",
    )
    _ = syncing.add_argument(
        "--source",
        help="the name of the World's directory source that holds the cases' "
        + "vignettes, needed when it has more than one",
    )
    _ = syncing.add_argument(
        "--data",
        type=Path,
        help="what to load: a directory with factors.toml and cases-<language>.toml "
        + f"(the World's {DATA}/)",
    )
    _ = syncing.add_argument(
        "--facts",
        type=Path,
        action="append",
        help="more model facts to load, beside the bundled ones and the World's",
    )
    syncing.set_defaults(run=_sync_archive)

    repair_parser = commands.add_parser(
        "repair-data",
        help="move the archive's families whose vignettes were renamed or changed at "
        + "their source",
    )
    _ = repair_parser.add_argument(
        "--world",
        type=Path,
        help="the World directory whose source holds the vignettes (CHATDDX_WORLD)",
    )
    _ = repair_parser.add_argument(
        "--source",
        help="the name of the World's directory source to survey, needed when it "
        + "has more than one",
    )
    _ = repair_parser.add_argument(
        "--dry-run", action="store_true", help="list the repairs without making them"
    )
    repair_parser.set_defaults(run=_repair_data)

    wipe_parser = commands.add_parser(
        "wipe-data",
        help="delete what a person owns and unshare what they collaborate on; "
        + "person provision shares it back, and leaves the forks it deleted deleted",
    )
    _ = wipe_parser.add_argument("user", help="the person's login")
    wipe_parser.set_defaults(run=_wipe_data)

    exporting = commands.add_parser(
        "export-data",
        help="write what a person holds of the archive's cases, their expectations "
        + "and appendices, into the data set's cases files, for git to keep and "
        + "sync-archive to load; --json and --from split it between where the store "
        + "is and where the data set is",
    )
    _ = exporting.add_argument(
        "user", nargs="?", help="the person's login, unless --from is given"
    )
    _ = exporting.add_argument(
        "--json",
        action="store_true",
        help="print what the person holds, as --from reads it, and write no files",
    )
    _ = exporting.add_argument(
        "--from",
        dest="source",
        metavar="FILE",
        help="merge what export-data --json printed, a file or - for stdin, instead "
        + "of reading the store",
    )
    _ = exporting.add_argument(
        "--world", type=Path, help="the World directory (CHATDDX_WORLD)"
    )
    _ = exporting.add_argument(
        "--data",
        type=Path,
        help="where to write: a directory with cases-<language>.toml "
        + f"(the World's {DATA}/)",
    )
    _ = exporting.add_argument(
        "--case",
        action="append",
        help="only this case of the data, by its id; given again for more",
    )
    _ = exporting.add_argument(
        "--dry-run",
        action="store_true",
        help="say what would be written, write nothing",
    )
    exporting.set_defaults(run=_export_data)

    imp = commands.add_parser(
        "import-engine",
        help="write the models, engines, endpoints and hosts of the vLLM servers "
        + "o11n.vllm reports describe",
    )
    _ = imp.add_argument(
        "reports",
        nargs="+",
        help="each host's report: its URL, such as "
        + "http://vllm-pelle.data.int.kompismoln.se/, a file, or - for stdin",
    )
    _ = imp.add_argument(
        "--server",
        action="append",
        help="a server to import, by name (default: every server of every report)",
    )
    _ = imp.add_argument(
        "--engines",
        type=Path,
        required=True,
        help="the engines file to write the models and engines to, such as "
        + "worlds/kompismoln/engines.toml, which sync-archive loads with its World",
    )
    _ = imp.add_argument(
        "--endpoints",
        type=Path,
        required=True,
        help="the inventory file to write the endpoints and hosts to, such as "
        + "worlds/kompismoln/endpoints.toml, for a World inventory's include",
    )
    imp.set_defaults(run=_import_engine)

    terms = commands.add_parser(
        "import-snomed",
        help="write a SNOMED CT release's clinical findings as a terminology; the "
        + "release takes a licence, and so does what is written",
    )
    _ = terms.add_argument(
        "packages",
        nargs="+",
        type=Path,
        help="the release's zips as downloaded, an extension after the edition it "
        + "depends on",
    )
    _ = terms.add_argument(
        "--language",
        action="append",
        help="a language to keep the terms of, such as sv (default: every one)",
    )
    _ = terms.add_argument(
        "--root",
        default=snomed.CLINICAL_FINDING,
        help="the concept to keep the kinds of (default: clinical finding, %(default)s)",
    )
    _ = terms.add_argument(
        "--to",
        type=Path,
        required=True,
        help="the file to write, such as snomed.terminology, which git ignores",
    )
    terms.set_defaults(run=_import_snomed)

    entities = commands.add_parser(
        "import-icd11",
        help="write ICD-11's foundation as a terminology, read from WHO's ICD-API as "
        + "deployed locally; only for another release than the one chatddx ships with",
    )
    _ = entities.add_argument(
        "url", help="where the ICD-API answers, such as http://localhost:8382"
    )
    _ = entities.add_argument(
        "--language",
        action="append",
        required=True,
        help="a language to read the terms in, such as sv, one the API was deployed with",
    )
    _ = entities.add_argument(
        "--release", help="such as 2026-01 (default: the one the API answers with)"
    )
    _ = entities.add_argument(
        "--root",
        help="the number of the entity to keep the kinds of, the last of its URI "
        + "(default: the whole foundation); 455013390 is every ICD category",
    )
    _ = entities.add_argument(
        "--without",
        action="append",
        metavar="NUMBER",
        help="an entity to leave out with its kinds, such as 979408586, the extension "
        + "codes, which aren't diagnoses",
    )
    _ = entities.add_argument(
        "--to",
        type=Path,
        required=True,
        help="the file to write, compressed when it ends in .xz",
    )
    entities.set_defaults(run=_import_icd11)

    lookups = commands.add_parser(
        "count-lookups",
        help="count how many of the diagnoses in the stored answers a terminology knows, "
        + "and how many a person would be asked about; prints counts alone, as the "
        + "answers are sensitive, and writes nothing",
    )
    _ = lookups.add_argument(
        "terminology",
        nargs="?",
        type=Path,
        default=TERMINOLOGY,
        help="a file that an import-... command wrote (default: the ICD-11 chatddx "
        + "ships with)",
    )
    _ = lookups.add_argument(
        "--lines",
        action="store_true",
        help="count answers in text too, each line taken for a diagnosis, prose included",
    )
    lookups.set_defaults(run=_count_lookups)

    coding = commands.add_parser(
        "try-coding",
        help="try having two models say which ICD-11 concept each diagnosis in the "
        + "stored answers is: on hidden synonyms, whose concepts are known, then on "
        + "texts drawn from the answers, which are sensitive and sent to both endpoints, "
        + "where they are cleared; prints counts alone of the answers, and ICD-11's own "
        + "synonyms that both got wrong, and keeps nothing",
    )
    _ = coding.add_argument(
        "endpoint", nargs=2, help="an endpoint in the World's inventory"
    )
    _ = coding.add_argument(
        "--synonyms",
        type=int,
        default=200,
        help="how many to hide, 0 for the texts alone (default: 200)",
    )
    _ = coding.add_argument(
        "--texts",
        type=int,
        default=300,
        help="how many to draw, 0 for the synonyms alone (default: 300)",
    )
    _ = coding.add_argument(
        "--reasoning",
        nargs="+",
        choices=LEVELS,
        default=["off"],
        help="how much the models reason, or the nearest they can: one level, or one an "
        + "endpoint (default: off)",
    )
    _ = coding.add_argument(
        "--check",
        action="store_true",
        help="then ask you, at the terminal, whether some of the texts name their "
        + "target, those that the models or the pattern tell apart above all; shows the "
        + "texts, and ends in counts",
    )
    _ = coding.add_argument(
        "--world",
        type=Path,
        help="the World directory whose endpoints are asked (CHATDDX_WORLD)",
    )
    coding.set_defaults(run=_try_coding)

    unreads = commands.add_parser(
        "count-unread",
        help="count why the stored answers that don't read don't, by the model and what "
        + "was asked of it; prints counts alone, as the answers are sensitive, and "
        + "writes nothing",
    )
    unreads.set_defaults(run=_count_unread)

    shell = commands.add_parser(
        "repl",
        help="the chatddx shell: choose a configuration, see what would be sent, and "
        + "run it under its model's handle and score it",
    )
    _ = shell.add_argument("login", help="who you are in the shell")
    _ = shell.add_argument(
        "--world",
        type=Path,
        help="the World directory whose endpoints and vignettes the shell uses "
        + "(CHATDDX_WORLD)",
    )
    _ = shell.add_argument(
        "--history",
        type=Path,
        default=HISTORY,
        help=f"where the lines you type are kept ({HISTORY})",
    )
    shell.set_defaults(run=_repl)

    scripted = commands.add_parser(
        "scripted-runs",
        help="run the World's scripted runs (_runs/*.toml) for a person, each answered "
        + "by the fake vLLM from its script, and score them",
    )
    _ = scripted.add_argument("login", help="whose runs they are")
    _ = scripted.add_argument(
        "--world",
        type=Path,
        help="the World whose scripted runs to run (CHATDDX_WORLD)",
    )
    _ = scripted.add_argument(
        "--again",
        action="store_true",
        help="run a scripted run whose trial the person has a run of already",
    )
    _ = scripted.add_argument(
        "name", nargs="*", help="the scripted runs to run, by name (every one)"
    )
    scripted.set_defaults(run=_scripted_runs)

    reviewed = commands.add_parser(
        "scripted-review",
        help="write a review's worth of a case for a person: their expectation of it in "
        + "many versions and dozens of evaluations of it over the last weeks, each "
        + "answered by the fake vLLM as well as a quality drawn for its version has it",
    )
    _ = reviewed.add_argument("login", help="whose review it is")
    _ = reviewed.add_argument("case", help="the case, by its title")
    _ = reviewed.add_argument(
        "--world", type=Path, help="the World it is written in (CHATDDX_WORLD)"
    )
    _ = reviewed.add_argument(
        "--schema", default="targets", help="the expectation schema (targets)"
    )
    _ = reviewed.add_argument(
        "--gatherings", type=int, default=40, help="how many evaluations (40)"
    )
    _ = reviewed.add_argument(
        "--versions", type=int, default=12, help="how many expectations (12)"
    )
    _ = reviewed.add_argument(
        "--days", type=int, default=42, help="over how many days past (42)"
    )
    _ = reviewed.add_argument("--seed", type=int, default=1, help="the draw's seed (1)")
    reviewed.set_defaults(run=_scripted_review)

    composing = commands.add_parser(
        "scripted-compose",
        help="write a few weeks of composing for each of a person's configurations: "
        + "versions of it and dozens of gatherings of it, baselines, reviews and "
        + "tries, each answered by the fake vLLM as well as a quality drawn for its "
        + "version has it",
    )
    _ = composing.add_argument("login", help="whose configurations they are")
    _ = composing.add_argument(
        "--world", type=Path, help="the World it is written in (CHATDDX_WORLD)"
    )
    _ = composing.add_argument(
        "--schema", default="targets", help="the expectation schema (targets)"
    )
    _ = composing.add_argument(
        "--gatherings",
        type=int,
        default=36,
        help="how many gatherings of each configuration (36)",
    )
    _ = composing.add_argument(
        "--versions",
        type=int,
        default=6,
        help="how many versions of each configuration (6)",
    )
    _ = composing.add_argument(
        "--days", type=int, default=42, help="over how many days past (42)"
    )
    _ = composing.add_argument(
        "--seed", type=int, default=1, help="the draw's seed (1)"
    )
    composing.set_defaults(run=_scripted_compose)

    api = commands.add_parser(
        "api",
        help="serve the chatddx API over HTTP, with its documentation at /api/docs",
    )
    _serving(api, "the API")
    api.set_defaults(run=_api)

    portal_parser = commands.add_parser(
        "portal",
        help="serve the portal over HTTP, and the API with it at /api/, with no "
        + "worker: chatddx worker runs beside it",
    )
    _serving(portal_parser, "the portal")
    portal_parser.set_defaults(run=_portal)

    run_parser = commands.add_parser(
        "run",
        help="serve the portal over HTTP, the API with it at /api/, and a worker in "
        + "the same process, for development",
    )
    _serving(run_parser, "the portal")
    _ = run_parser.add_argument(
        "--watch",
        action="store_true",
        help="build the frontend in frontend/ as it changes, while the portal is served",
    )
    run_parser.set_defaults(run=_run)

    worker = commands.add_parser(
        "worker",
        help="send and score the runs queued for the worker, until stopped; what it "
        + "holds then is queued again",
    )
    _ = worker.add_argument(
        "--world",
        type=Path,
        help="the World directory whose endpoints and vignettes the worker uses "
        + "(CHATDDX_WORLD)",
    )
    worker.set_defaults(run=_worker)

    openapi = commands.add_parser(
        "openapi",
        help="print the API's OpenAPI document, as frontend/openapi.json keeps it",
    )
    openapi.set_defaults(run=_openapi)

    localing = commands.add_parser(
        "locale",
        help="the catalogs in src/chatddx/locale/catalogs/, kept in step with the "
        + "messages the portal and its islands say, with English as the source",
    )
    locale_commands = localing.add_subparsers(required=True)
    locale_check = locale_commands.add_parser(
        "check",
        help="write nothing; fail while a catalog is behind the code",
    )
    locale_check.set_defaults(run=_locale, localing="check")
    locale_pending = locale_commands.add_parser(
        "pending",
        help="write nothing; flag the messages untranslated, and fail while one is",
    )
    locale_pending.set_defaults(run=_locale, localing="pending")
    locale_write = locale_commands.add_parser(
        "write",
        help="write the catalogs behind the code, and say what is left to translate",
    )
    _ = locale_write.add_argument(
        "tag",
        nargs="*",
        help="a locale to begin a catalog of as well, such as sv",
    )
    locale_write.set_defaults(run=_locale, localing="write")

    fake = commands.add_parser(
        "fake-vllm",
        help="serve a fake vLLM for a model, set up by vllm serve's own flags",
    )
    _ = fake.add_argument(
        "--release",
        choices=RELEASES,
        default="0.24",
        help="the vLLM release it answers as (0.24)",
    )
    _ = fake.add_argument(
        "--delay", type=float, default=0.03, help="seconds between streamed tokens"
    )
    _ = fake.add_argument(
        "--runaway",
        action="store_true",
        help="go on with newlines till max_tokens or the context runs out, after a "
        + "text answer or before a document's closing brace, as gpt-oss does at times",
    )
    _ = fake.add_argument(
        "--script",
        type=Path,
        help="answer each request with the next [[turn]] of this TOML file instead",
    )
    _ = fake.add_argument("model", help="the model, as vllm serve takes it")
    _ = fake.add_argument(
        "argv",
        nargs=argparse.REMAINDER,
        help="vllm serve's flags, such as --served-model-name, --reasoning-parser, "
        + "--enable-auto-tool-choice, --tool-call-parser, --host and --port",
    )
    fake.set_defaults(run=_fake_vllm)

    fakes = commands.add_parser(
        "fake-engines",
        help="serve the World's fake engines, each where its endpoint's start-up says, "
        + "and stand in for its remote engines on this machine, till Ctrl-C",
    )
    _ = fakes.add_argument(
        "--world",
        type=Path,
        help="the World directory whose endpoints to serve (CHATDDX_WORLD)",
    )
    _ = fakes.add_argument(
        "--delay", type=float, default=0.03, help="seconds between streamed tokens"
    )
    _ = fakes.add_argument(
        "--runaway", action="store_true", help="as fake-vllm's --runaway"
    )
    _ = fakes.add_argument(
        "endpoint",
        nargs="*",
        help="the endpoints to serve, each a fake's (every endpoint of the World)",
    )
    fakes.set_defaults(run=_fake_engines)

    args = parser.parse_args(argv)
    args.run(args)

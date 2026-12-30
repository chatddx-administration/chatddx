import json
from collections import Counter
from collections.abc import Iterable
from typing import Self

from pydantic import JsonValue
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from chatddx.bench import Bench, Graded, ScoringEvent
from chatddx.catalog.titles import display_digest
from chatddx.factors.base import Finding, resolve
from chatddx.factors.request import Skeleton
from chatddx.factors.response import Part, parts
from chatddx.factors.scoring import Judge, Scorer, View
from chatddx.factors.select import select
from chatddx.ledger import Call, ItemKey, RunItem, ScoreItem
from chatddx.runner import (
    NO_EXPECTATION,
    STOPPED,
    Delta,
    ItemEnded,
    JudgeAnswered,
    JudgeAsked,
    Noted,
    Outcome,
    RunEvent,
    Streamed,
    ToolRan,
    outcome as ended,
    usage,
    used,
)
from chatddx.scorers.aggregate import mean, stderr
from chatddx.scorers.answer import Answer, read
from chatddx.scorers.scorer import NO_ANSWER, NO_TARGET
from chatddx.scorers.shipped import unit_of

LABEL = "dim"
REFUSED = "red"
VALID = "green"
LATER = "yellow"
_REASONING = "#5f87af"

STYLES: dict[Outcome, str] = {
    "stopped": REFUSED,
    "errored": REFUSED,
    "unread": REFUSED,
    "completed": "",
    "invalid": REFUSED,
    "valid": VALID,
    "salvaged": LATER,
}

TOKENS = len("tokens")

# Policy: what the scoring pass notes of an answer, which show_answer says already.
_ANSWERED = frozenset({"answer.unread", "answer.invalid", "answer.salvaged"})

_NAMED = 10

_UNTARGETED: tuple[JsonValue, ...] = (NO_TARGET, NO_EXPECTATION)


def finding(f: Finding, times: int = 1) -> Text:
    return Text(
        f"[{f.level}] {f.code}: {f.message}" + (f" (×{times})" if times > 1 else ""),
        style=LATER if f.level == "warning" else LABEL,
    )


def counted(findings: Iterable[Finding]) -> list[tuple[Finding, int]]:
    first: dict[tuple[str, str, str], Finding] = {}
    times: Counter[tuple[str, str, str]] = Counter()
    for f in findings:
        said = (f.level, f.code, f.message)
        _ = first.setdefault(said, f)
        times[said] += 1
    return [(f, times[said]) for said, f in first.items()]


def scored_findings(graded: Iterable[Graded], read: bool = False) -> list[Finding]:
    found: dict[Finding, None] = {}
    for g in graded:
        if g.score is None:
            continue
        noted = () if g.score.finished is None else g.score.finished.findings
        for f in (*noted, *g.findings):
            if not (read and f.code in _ANSWERED):
                found[f] = None
    return list(found)


def writes(values: dict[str, JsonValue], prefix: str = "") -> str:
    fields: list[str] = []
    for key, value in values.items():
        if isinstance(value, dict):
            fields.append(writes(value, f"{prefix}{key}."))
        else:
            fields.append(f"{prefix}{key}={json.dumps(value, ensure_ascii=False)}")
    return " ".join(field for field in fields if field)


def display_some(names: Iterable[str]) -> str:
    listed = list(names)
    more = len(listed) - _NAMED
    return " ".join(listed[:_NAMED]) + (f" and {more} more" if more > 0 else "")


def display_clipped(text: str, lines: int = 30) -> str:
    kept = text.splitlines()
    if len(kept) <= lines:
        return text
    return "\n".join(kept[:lines]) + f"\n… {len(kept) - lines} more lines"


def display_value(value: float | None, unit: str = "") -> str:
    if value is None:
        return "—"
    return unit + (str(int(value)) if value.is_integer() else f"{value:.3g}")


def display_clipped_line(text: str, width: int = 60) -> str:
    line = text.splitlines()[0] if text else ""
    return line if len(line) <= width else line[: width - 1] + "…"


class Transcript:
    def __init__(self, console: Console):
        self.console: Console = console
        self.at_start: bool = True
        self.labelled: bool = False
        self.held: str = ""
        self.kind: str | None = None

    def event(self, event: RunEvent) -> None:
        match event:
            case Streamed(delta=Delta(kind=kind, text=text)) if kind != self.kind:
                self.begin({"reasoning": "reasoning", "content": None}.get(kind, text))
                self.kind = kind
                if kind != "tool_call":
                    self.write(text, _REASONING if kind == "reasoning" else "")
            case Streamed(delta=Delta(kind=kind, text=text)):
                self.write(text, _REASONING if kind == "reasoning" else "")
            case ToolRan(run=ran):
                self.begin("result")
                self.write(ran.result if ran.error is None else f"error: {ran.error}")
                self.begin(None)
            case ItemEnded(item=item):
                self.begin(None)
                into, out = usage(item)
                calls = len(item.calls)
                rounds = f", {calls} requests" if calls > 1 else ""
                if into or out:
                    used = f"{into} in, {out} out" if into else f"{out} out"
                    self.console.out(f"({used}{rounds})", style=LABEL, highlight=False)
            case Noted(finding=noted):
                self.begin(None)
                self.console.print(finding(noted))
            case _:
                pass

    def item(self, item: RunItem) -> None:
        self._message(item.call)
        for turn in item.turns:
            for ran in turn.tools:
                self.event(ToolRan(item.key, ran))
            if turn.call is not None:
                self._message(turn.call)
        self.event(ItemEnded(item))

    def _message(self, call: Call) -> None:
        for part in parts(call.response or {}):
            match part:
                case Part("tool_call", arguments, name):
                    self.begin(name)
                    self.write(arguments)
                case Part(kind, text) if text.strip():
                    self.begin("reasoning" if kind == "reasoning" else None)
                    self.write(text.rstrip(), _REASONING if kind == "reasoning" else "")
                case _:
                    pass

    def write(self, text: str, style: str = "") -> None:
        if self.labelled:
            text = text.lstrip()
        if text.isspace():
            self.held += text
        elif text:
            self._out(self.held + text, style)

    def begin(self, label: str | None) -> None:
        self.kind = None
        self.held = ""
        if not self.at_start:
            self.console.out("")
            self.at_start = True
        self.labelled = False
        if label:
            self.console.out(f"[{label}] ", style=LABEL, end="", highlight=False)
            self.at_start = False
            self.labelled = True

    def _out(self, text: str, style: str = "") -> None:
        self.console.out(text, style=style or None, end="", highlight=False)
        self.held = ""
        self.at_start = text.endswith("\n")
        self.labelled = False


class Tally:
    def __init__(self, console: Console, width: int, case: str):
        self.console: Console = console
        self.width: int = width
        self.case: str = case
        self.tokens: int = 0
        self.counted: bool = False
        self.last: bool = False
        self.live: Live = Live(self._line(), console=console, auto_refresh=False)

    def __enter__(self) -> Self:
        self.live.start(refresh=True)
        return self

    def __exit__(self, *_: object) -> None:
        if self.last:
            self.last = False
            self.live.update(self._line())
        self.live.stop()
        if not self.console.is_terminal:
            self.console.line()

    def count(self, tokens: int) -> None:
        self.tokens = tokens
        self.live.update(self._line(), refresh=True)

    def stopping(self) -> None:
        self.last = True
        self.live.update(self._line(), refresh=True)

    def end(self, tokens: int, word: str, style: str, said: str | None) -> None:
        self.tokens, self.counted, self.last = tokens, True, False
        line = self._line()
        _ = line.append(f"  {word}", style=style)
        if said is not None:
            _ = line.append(f"  {display_clipped_line(said)}", style=REFUSED)
        self.live.update(line, refresh=True)

    def _line(self) -> Text:
        tokens = str(self.tokens) if self.counted else f"~{self.tokens}"
        line = Text(f"{self.case:<{self.width}}  {tokens:>{TOKENS}}")
        if self.last:
            _ = line.append(
                "  stopping after this case (Ctrl-C again stops it now)", LATER
            )
        return line


class JudgeLines:
    def __init__(self, console: Console, bench: Bench) -> None:
        self.console: Console = console
        self.bench: Bench = bench
        self.asked: JudgeAsked | None = None
        self.tally: Tally | None = None

    def event(self, event: ScoringEvent) -> None:
        bench = self.bench
        match event:
            case JudgeAsked(key=key, scorer=scorer, view=view, judge=judge):
                self.close()
                seeds = len(resolve(bench.store.get, judge, Judge).seeds)
                label = bench.labels(scorer).get(view, f"view {view}")
                said = (
                    f"judging {bench.title(key.case)}: {label} by {bench.title(judge)}, "
                    + f"seed {event.seed_index + 1} of {seeds}"
                )
                self.asked = event
                self.tally = Tally(self.console, len(said), said).__enter__()
            case Streamed(delta=delta) if self.tally is not None:
                self.tally.count(delta.tokens)
            case JudgeAnswered(call=judged, verdict=verdict) if self.tally is not None:
                assert self.asked is not None
                scorer = resolve(bench.store.get, self.asked.scorer, Scorer)
                view = scorer.views[self.asked.view]
                said, _ = _verdict_of(view, verdict)
                word, style = (said, "") if said is not None else ("unread", REFUSED)
                self.tally.end(used(judged.call)[1], word, style, judged.call.error)
                self.close()
            case _:
                pass

    def close(self) -> None:
        if self.tally is not None:
            self.tally.__exit__()
            self.tally = None


# Dependency: `at` as the verdict metrics read it: src/chatddx/scorers/verdicts.py.
def _verdict_of(view: View, verdict: JsonValue | None) -> tuple[str | None, str | None]:
    if verdict is None:
        return None, None
    at = view.params.get("at")
    if not isinstance(at, str) or not isinstance(verdict, dict):
        return display_clipped_line(_shown(verdict)), None
    picked = select(verdict, at)
    said = f"{at.rsplit('/', 1)[-1]} {_shown(picked[0]) if picked else '—'}"
    top = at.split("/")[1] if at.startswith("/") else None
    rest = [v for k, v in verdict.items() if k != top and isinstance(v, str)]
    return said, " ".join(rest) or None


def show_judged(console: Console, bench: Bench, graded: list[Graded]) -> None:
    table = Table(box=None, show_header=False, padding=(0, 1, 0, 2))

    for g in graded:
        if g.score is None:
            continue
        for item in g.score.items:
            view = g.scorer.views[item.view]
            for n, judged in enumerate(item.judge_calls):
                judge = resolve(bench.store.get, judged.judge, Judge)
                skeleton = resolve(bench.store.get, judge.skeleton, Skeleton)
                said, why = _verdict_of(
                    view, read(skeleton, judged.call.response).value
                )
                table.add_row(
                    g.label(item.view) if n == 0 else "",
                    f"{bench.title(judged.judge)}, seed {judged.seed_index + 1}",
                    said or Text("unread", style=REFUSED),
                    Text(judged.call.error, style=REFUSED)
                    if judged.call.error is not None
                    else (why or ""),
                )

    if table.row_count:
        console.print("judged", style="bold")
        console.print(table)


def outcome(skeleton: Skeleton, item: RunItem) -> tuple[str, str, str | None]:
    word, why = ended(skeleton, item)
    return word, STYLES[word], why


def show_answer(
    console: Console, skeleton: Skeleton, item: RunItem, graded: list[Graded]
) -> None:
    last = item.calls[-1]
    answer = read(skeleton, last.response)

    if last.error is not None:
        console.print(Text(last.error, style=REFUSED))

    if answer.value is None:
        if last.error != STOPPED:
            console.print(Text(f"unread: {answer.problem}", style=REFUSED))
        return

    if answer.salvaged:
        console.print(
            "salvaged: cut short, and read with its structure closed", style=LATER
        )

    if skeleton.output_schema is not None:
        if answer.problem is None:
            console.print("valid", style=VALID)
        else:
            console.print(Text(f"invalid: {answer.problem}", style=REFUSED))

    _views(console, answer, graded)


def _views(console: Console, answer: Answer, graded: list[Graded]) -> None:
    seen: set[tuple[str, str | None]] = set()
    labels: set[str] = set()

    for g in graded:
        for i, view in enumerate(g.scorer.views):
            items = view.output_items(answer.value)
            if (view.output, view.split) in seen or items == [answer.value]:
                continue
            seen.add((view.output, view.split))
            label = g.label(i)
            shown = label if label not in labels else f"{label} ({g.name})"
            console.print(shown, style="bold")
            labels.add(label)
            for n, picked in enumerate(items, 1):
                console.print(Text(f"  {n}. {_shown(picked)}"))
            if not items:
                console.print("  nothing", style=LABEL)


def _shown(value: JsonValue) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _detail(detail: JsonValue) -> Text:
    if not isinstance(detail, dict):
        return Text("" if detail is None else display_clipped_line(_shown(detail)))
    text = Text()
    match detail:
        case {"answer": str() as answer}:
            _ = text.append(display_clipped_line(answer))
        case {"seeds": list() as seeds}:
            values = [s if isinstance(s, float | int) else None for s in seeds]
            _ = text.append("by seed: " + ", ".join(display_value(v) for v in values))
        case {"voices": list() as voices}:
            each = [v.get("value") if isinstance(v, dict) else None for v in voices]
            values = [v if isinstance(v, float | int) else None for v in each]
            _ = text.append("by voice: " + ", ".join(display_value(v) for v in values))
        case _:
            pass
    if isinstance(reason := detail.get("reason"), str):
        _ = text.append(f"  {reason}" if text else reason, style=LABEL)
    return text if text or not detail else Text(display_clipped_line(_shown(detail)))


def show_scores(console: Console, graded: list[Graded]) -> None:
    if not graded:
        return

    console.print("scores", style="bold")
    table = Table(box=None, show_header=False, padding=(0, 1, 0, 2))
    untargeted: dict[str, list[str]] = {}

    for g in graded:
        if g.score is None:
            table.add_row(g.name, "", "", Text(f"not scored: {g.refused}", LATER))
            continue
        shown = False
        for item in g.score.items:
            if item.detail in _UNTARGETED:
                untargeted.setdefault(g.name, []).append(g.label(item.view))
                continue
            table.add_row(
                g.name if not shown else "",
                g.label(item.view),
                display_value(item.value, unit_of(g.scorer, item.view)),
                _detail(item.detail),
            )
            shown = True

    if table.row_count:
        console.print(table)

    _untargeted(console, untargeted)


def show_table(
    console: Console, names: dict[str, str], items: list[RunItem], graded: list[Graded]
) -> None:
    scored = [g for g in graded if g.score is not None]
    held: dict[tuple[str, int, ItemKey], ScoreItem] = {}

    for g in scored:
        assert g.score is not None
        for s in g.score.items:
            held[(g.name, s.view, s.key)] = s

    columns: list[tuple[Graded, int]] = []
    untargeted: dict[str, list[str]] = {}

    for g in scored:
        for i in range(len(g.scorer.views)):
            found = [held.get((g.name, i, item.key)) for item in items]
            if found and all(s is not None and s.detail in _UNTARGETED for s in found):
                untargeted.setdefault(g.name, []).append(g.label(i))
            else:
                columns.append((g, i))

    table = Table(box=None, header_style="bold")
    table.add_column("case")

    for g, i in columns:
        table.add_column(f"{g.name}\n{g.label(i)}")

    def title(item: RunItem) -> tuple[str, int]:
        return names.get(
            item.key.case, display_digest(item.key.case)
        ), item.key.replicate

    for item in sorted(items, key=title):
        values = [held.get((g.name, i, item.key)) for g, i in columns]
        table.add_row(
            names.get(item.key.case, display_digest(item.key.case)),
            *(
                display_value(None if s is None else s.value, unit_of(g.scorer, i))
                for s, (g, i) in zip(values, columns, strict=True)
            ),
        )

    if columns and items:
        console.print(table)

    _untargeted(console, untargeted, " in any case")

    for g in graded:
        if g.score is None:
            console.print(Text(f"{g.name}: not scored: {g.refused}", LATER))


def _untargeted(console: Console, held: dict[str, list[str]], where: str = "") -> None:
    if held:
        said = "; ".join(f"{name} {', '.join(labels)}" for name, labels in held.items())
        console.print(Text(f"no target{where}: {said}", style=LABEL))


def show_summary(console: Console, graded: list[Graded]) -> None:
    held: dict[tuple[str, int], list[ScoreItem]] = {}
    labels: dict[tuple[str, int], str] = {}
    units: dict[tuple[str, int], str] = {}

    for g in graded:
        if g.score is None:
            continue
        for i in range(len(g.scorer.views)):
            _ = labels.setdefault((g.name, i), g.label(i))
            _ = units.setdefault((g.name, i), unit_of(g.scorer, i))
            held.setdefault((g.name, i), []).extend(
                s for s in g.score.items if s.view == i
            )

    if not held:
        return

    table = Table(box=None, header_style="bold")
    columns = ("scorer", "view", "scored", "mean", "stderr")

    for column in (*columns, "no answer", "no target", "no value"):
        table.add_column(column)

    shown: set[str] = set()

    for (name, i), found in held.items():
        if not found:
            continue
        values = [s.value for s in found if s.value is not None]
        unvalued = [s.detail for s in found if s.value is None]
        unanswered = sum(d == NO_ANSWER for d in unvalued)
        untargeted = sum(d in _UNTARGETED for d in unvalued)
        table.add_row(
            name if name not in shown else "",
            labels[(name, i)],
            str(len(values)),
            display_value(mean(values), units[(name, i)]) if values else "—",
            display_value(stderr(values)) if values else "—",
            *(
                str(n) if n else ""
                for n in (
                    unanswered,
                    untargeted,
                    len(unvalued) - unanswered - untargeted,
                )
            ),
        )
        shown.add(name)

    console.print(table)

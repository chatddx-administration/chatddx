from collections.abc import Sequence
from datetime import datetime
from statistics import fmean
from typing import ClassVar, Literal, NamedTuple, cast
from uuid import UUID

from pydantic import AwareDatetime, Field, JsonValue, model_validator

from chatddx.factors.base import Code, Digest, Finding, Frozen, StructuralError, resolve
from chatddx.factors.bundle import Registry
from chatddx.factors.engine import served_model_name
from chatddx.factors.request import Skeleton
from chatddx.factors.scoring import (
    Expectation,
    ExpectationRef,
    Judge,
    JudgeRef,
    Scorer,
    Scoring,
    ScoringRef,
)
from chatddx.factors.select import reaches
from chatddx.factors.trial import Execution, Trial

from .call import Call, attest_model, check_execution
from .record import (
    ItemKey,
    Record,
    UtcDatetime,
    check_log,
    check_seal,
    seal_rows,
)
from .run import Endpoint, Run


class JudgeCall(Frozen):
    judge: JudgeRef
    seed_index: int = Field(ge=0)
    call: Call
    # Policy: named where a case has several voices, whose judge is asked for each.
    expectation: ExpectationRef | None = None


class JudgeEndpoint(Frozen):
    judge: JudgeRef
    endpoint: Endpoint


class ScoreStarted(Record):
    sensitive: ClassVar[bool] = False
    schema_version: ClassVar[int] = 2
    stage: Literal["started"] = "started"
    score: UUID
    run: UUID
    at: UtcDatetime
    rig: Code
    scorer_version: int = Field(ge=1)
    scoring: ScoringRef
    execution: Execution = Execution()
    endpoints: tuple[JudgeEndpoint, ...] = ()


class ScoreFinished(Record):
    stage: Literal["finished"] = "finished"
    score: UUID
    at: UtcDatetime
    findings: tuple[Finding, ...] = ()
    seal: Digest


class Spoken(NamedTuple):
    expectation: str | None
    value: float | None
    detail: JsonValue


def together(spoken: Sequence[Spoken]) -> tuple[float | None, JsonValue]:
    """The value and detail of an item of these voices: the mean of those with a value,
    and each voice's own; or the one's, where it speaks alone and so isn't named."""
    if [s.expectation for s in spoken] == [None]:
        return spoken[0].value, spoken[0].detail
    values = [s.value for s in spoken if s.value is not None]
    each: list[JsonValue] = [s._asdict() for s in spoken]
    return fmean(values) if values else None, {"voices": each}


class ScoreItem(Record):
    schema_version: ClassVar[int] = 2
    score: UUID
    key: ItemKey
    view: int = Field(ge=0)
    value: float | None = Field(allow_inf_nan=False)
    detail: JsonValue = None
    judge_calls: tuple[JudgeCall, ...] = ()

    @property
    def spoken(self) -> list[Spoken]:
        """What the item comes to for each voice its value is the mean of: itself alone,
        where its case has but one on the view."""
        match self.detail:
            case {"voices": list() as voices}:
                return [
                    Spoken(
                        str(v["expectation"]),
                        cast(float | None, v["value"]),
                        v["detail"],
                    )
                    for v in voices
                    if isinstance(v, dict)
                ]
            case _:
                return [Spoken(None, self.value, self.detail)]

    def calls_for(self, expectation: str | None) -> tuple[JudgeCall, ...]:
        return tuple(c for c in self.judge_calls if c.expectation == expectation)


class Score(Frozen):
    started: ScoreStarted
    finished: ScoreFinished | None = None
    items: tuple[ScoreItem, ...] = ()

    @model_validator(mode="after")
    def _log(self) -> "Score":
        finished = () if self.finished is None else (self.finished,)
        rows = (self.started, *finished, *self.items)
        check_log(self.started, self.finished, [r.score for r in rows])
        return self

    def seal(self) -> str:
        return seal_rows(self.started, items=self.items)

    def finish(
        self, at: AwareDatetime, findings: Sequence[Finding] = ()
    ) -> ScoreFinished:
        return ScoreFinished(
            score=self.started.score, at=at, findings=tuple(findings), seal=self.seal()
        )


def check_score(score: Score, run: Run, registry: Registry) -> list[Finding]:
    started = score.started
    if started.run != run.started.run:
        raise StructuralError("score does not belong to this run")
    scoring = resolve(registry.get, started.scoring, Scoring)
    scorer = resolve(registry.get, scoring.scorer, Scorer)
    judges = {j: resolve(registry.get, j, Judge) for j in scorer.judges}
    trial = resolve(registry.get, run.started.trial, Trial)
    schema = resolve(registry.get, trial.skeleton, Skeleton).output_schema
    findings = [
        Finding.of(
            "view.unreachable",
            "view %(view)s picks %(selector)s from the output, but the run's "
            + "output schema has no %(selector)s",
            subject=scoring.scorer,
            view=i,
            selector=repr(view.output),
        )
        for i, view in enumerate(scorer.views)
        if not reaches(schema, view.output)
    ]
    run_keys = {i.key for i in run.items}
    scored = [(i.key, i.view) for i in score.items]
    if len(set(scored)) != len(scored):
        raise StructuralError("duplicate score items")
    for item in score.items:
        if item.view >= len(scorer.views):
            raise StructuralError(f"score item view {item.view} is out of range")
        if item.key not in run_keys:
            raise StructuralError(f"score item {item.key} is not in the run")
        findings.extend(_judged(item, scorer.views[item.view].judge, judges))
        for judge in dict.fromkeys(jc.judge for jc in item.judge_calls):
            want = served_model_name(scoring.engine_of(judge), registry.get)
            calls = (jc.call for jc in item.judge_calls if jc.judge == judge)
            findings.extend(attest_model(calls, want, "judge engine", str(item.key)))
    if (ran := started.scorer_version) != scorer.version:
        findings.append(
            Finding.of(
                "score.scorer_code",
                "the scorer code ran at version %(ran)s of %(entry_point)s, not the "
                + "version the scorer pins (%(pinned)s)",
                subject=str(started.score),
                ran=ran,
                entry_point=scorer.entry_point,
                pinned=scorer.version,
            )
        )
    if (ended := run.finished) is None:
        findings.append(
            Finding.of(
                "score.run_unfinished",
                "the run hasn't finished",
                subject=str(started.score),
            )
        )
    elif ended.at > started.at:
        findings.append(
            Finding.of(
                "score.run_unfinished",
                "the score started before the run finished",
                subject=str(started.score),
            )
        )
    findings.extend(check_seal(score, str(started.score)))
    covered = {resolve(registry.get, e, Expectation).case for e in scoring.expectations}
    if uncovered := {k.case for k in run_keys} - covered:
        findings.append(
            Finding.of(
                "score.no_expectation",
                (
                    "%(num)s of the run's cases have no expectation in the scoring",
                    "%(num)s of the run's cases have no expectation in the scoring",
                ),
                subject=str(started.score),
                num=len(uncovered),
            )
        )
    expected = {(k, v) for k in run_keys for v in range(len(scorer.views))}
    if score.finished is not None and (missing := expected - set(scored)):
        findings.append(
            Finding.of(
                "score.incomplete",
                ("%(num)s item missing", "%(num)s items missing"),
                num=len(missing),
            )
        )
    calls = [jc.call for i in score.items for jc in i.judge_calls]
    sent: dict[ItemKey, datetime] = {}
    for item in score.items:
        for jc in item.judge_calls:
            at = jc.call.started_at
            sent[item.key] = min(sent.get(item.key, at), at)
    return findings + check_execution(started.execution, trial, calls, sent)


def _judged(
    item: ScoreItem, judge_ref: str | None, judges: dict[str, Judge]
) -> list[Finding]:
    asked: dict[str | None, list[int]] = {}
    for jc in item.judge_calls:
        if jc.judge != judge_ref:
            raise StructuralError(f"judge {jc.judge} is not view {item.view}'s judge")
        if jc.seed_index >= len(judges[jc.judge].seeds):
            raise StructuralError(f"judge seed index {jc.seed_index} out of range")
        asked.setdefault(jc.expectation, []).append(jc.seed_index)
    if any(len(set(seeds)) != len(seeds) for seeds in asked.values()):
        raise StructuralError(f"{item.key}: duplicate judge calls for view {item.view}")
    if judge_ref is None or item.value is None:
        return []
    called = min((len(seeds) for seeds in asked.values()), default=0)
    if called < (declared := len(judges[judge_ref].seeds)):
        return [
            Finding.of(
                "judge.incomplete",
                (
                    "view %(view)s's value rests on %(called)s of %(num)s judge seeds",
                    "view %(view)s's value rests on %(called)s of %(num)s judge seeds",
                ),
                subject=str(item.key),
                view=item.view,
                called=called,
                num=declared,
            )
        ]
    return []

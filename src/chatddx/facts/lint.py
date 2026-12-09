from collections.abc import Collection, Iterable, Mapping

from pydantic import JsonValue

from chatddx.factors.base import Finding, resolve
from chatddx.factors.bundle import Registry
from chatddx.factors.engine import model_of
from chatddx.factors.facts import (
    ContractFact,
    ModelFacts,
    Refusal,
    SamplingValues,
)
from chatddx.factors.lint import Languages, Reasons, asks_to_reason, lint
from chatddx.factors.request import Sampling, Skeleton
from chatddx.factors.scoring import Judge
from chatddx.factors.trial import Trial

from .models import Facts


def reasons(facts: Facts, registry: Registry) -> Reasons:
    def by_default(engine: str) -> bool | None:
        model = facts.about(engine, registry.get)
        return None if model is None else model.reasons_by_default()

    return by_default


def _model(subject: str, skeleton: Skeleton, model: ModelFacts) -> Iterable[Finding]:
    body = skeleton.body
    asked = (body.get("reasoning_effort"), body.get("chat_template_kwargs") or {})
    known = [
        (w.effort, w.chat_template_kwargs) for w in model.reasoning.realized().values()
    ]
    if asked != (None, {}) and asked not in known:
        yield Finding.of(
            "facts.reasoning_unmatched",
            "the configuration's reasoning settings match none of the model's "
            + "reasoning levels",
            subject=subject,
        )
    if "thinking_token_budget" in body and isinstance(model.reasoning.budget, Refusal):
        yield Finding(
            code="facts.budget_refused",
            message=model.reasoning.budget.refused,
            subject=subject,
        )
    match model.output.fact(skeleton.contract.kind):
        case Refusal(refused=reason):
            yield Finding(code="facts.output_refused", message=reason, subject=subject)
        case ContractFact(note=str() as note):
            yield Finding(
                level="info", code="facts.output_note", message=note, subject=subject
            )
        case _:
            pass
    yield from _room(subject, skeleton, model)


# Policy: a request has the model's context at most, less its prompt, which varies by
# case, so what is told is what leaves no room whatever the prompt, and reasoning with
# no budget only where engines narrow the context, as elsewhere it rarely runs out.
def _room(subject: str, skeleton: Skeleton, model: ModelFacts) -> Iterable[Finding]:
    context = model.context_length
    if context is None:
        return
    body = skeleton.body
    given = body.get("max_completion_tokens", body.get("max_tokens"))
    tokens = given if isinstance(given, int) else None
    if tokens is not None and tokens > context:
        yield Finding.of(
            "facts.output_over_context",
            "max output tokens of %(tokens)s are more than the %(context)s tokens of "
            + "the model's context, so every request is refused",
            subject=subject,
            tokens=tokens,
            context=context,
        )
    room = context if tokens is None else min(tokens, context)
    budget = body.get("thinking_token_budget")
    if isinstance(budget, int) and budget >= room:
        yield Finding.of(
            "facts.budget_over_room",
            "a reasoning budget of %(budget)s tokens leaves the answer none of the "
            + "%(room)s tokens a request has",
            subject=subject,
            budget=budget,
            room=room,
        )
    reasons = asks_to_reason(body)
    if reasons is None:
        reasons = model.reasons_by_default()
    if (
        budget is None
        and reasons
        and model.own_context_length is not None
        and model.reasoning.budget == "thinking_token_budget"
    ):
        yield Finding.of(
            "facts.reasoning_unbounded",
            "the model's engines serve it a shorter context than its own, and with no "
            + "reasoning budget the reasoning may take all of the %(room)s tokens a "
            + "request has and leave no answer",
            subject=subject,
            room=room,
        )


def _sampling(body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    return {k: body[k] for k in SamplingValues.model_fields if k in body}


def _recommended(model: ModelFacts) -> list[dict[str, JsonValue]]:
    return [
        _sampling(Sampling.model_validate(v.model_dump(exclude_none=True)).body())
        for v in model.sampling.recommended.values()
    ]


def _sampled_for(
    subject: str, skeleton: Skeleton, name: str | None, facts: Facts
) -> Iterable[Finding]:
    asked = _sampling(skeleton.body)
    own = facts.models.get(name or "")
    if not asked or (own is not None and asked in _recommended(own)):
        return
    if others := sorted(
        other
        for other, model in facts.models.items()
        if other != name and asked in _recommended(model)
    ):
        yield Finding.of(
            "facts.sampling_unmatched",
            "the configuration's sampling is what the facts recommend for "
            + "%(others)s, not for %(name)s",
            subject=subject,
            others=", ".join(others),
            name=str(name),
        )


def _pair(c: Trial | Judge, registry: Registry, facts: Facts) -> Iterable[Finding]:
    served = c.engine if isinstance(c, Trial) else c.model
    name = model_of(served, registry.get).name
    model = facts.about(served, registry.get)
    skeleton = resolve(registry.get, c.skeleton, Skeleton)
    if model is None:
        yield Finding.of(
            "facts.missing",
            "no facts about %(name)s, so model-level checks were skipped",
            level="info",
            subject=c.digest,
            name=repr(name),
        )
    else:
        yield from _model(c.digest, skeleton, model)
    yield from _sampled_for(c.digest, skeleton, name, facts)


def check_pairs(
    registry: Registry, facts: Facts, digests: Iterable[str] | None = None
) -> list[Finding]:
    findings: list[Finding] = []
    for d in registry if digests is None else digests:
        match registry.get(d):
            case Trial() | Judge() as c:
                findings.extend(_pair(c, registry, facts))
            case _:
                pass
    return findings


def lints(
    registry: Registry,
    facts: Facts,
    digests: Collection[str],
    languages: Languages | None = None,
    engines: Mapping[str, str] | None = None,
) -> list[Finding]:
    found = lint(
        registry,
        digests,
        languages=languages,
        reasons=reasons(facts, registry),
        engines=engines,
    )
    return found + check_pairs(registry, facts, digests)

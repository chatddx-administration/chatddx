import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence

from jsonschema import ValidationError, validators
from jsonschema.exceptions import SchemaError, relevance
from jsonschema.protocols import Validator
from pydantic import JsonValue
from referencing.exceptions import Unresolvable
from referencing.jsonschema import UnknownDialect, specification_with

from .base import Component, Finding, display_names, resolve
from .bundle import Registry
from .engine import (
    REASONING_FLAGS,
    LocalEngine,
    LocalModel,
    RemoteEngine,
    flag_names,
    flag_value,
    model_of,
    vllm_linted,
)
from .facts import ModelFacts
from .request import Compilation, NativeOutput, Output, Skeleton, ToolOutput
from .scoring import Expectation, ExpectationSchema, Judge, Scorer
from .select import reaches
from .trial import Trial

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_NIX_STORE = re.compile(r"^/nix/store/[0-9a-z]{32}-.+$")

Languages = Callable[[str], str | None]
Reasons = Callable[[str], bool | None]
_Validators = dict[str, Validator | str]


def _model(c: LocalModel, _: Registry) -> Iterable[Finding]:
    if not _COMMIT.match(c.revision):
        yield Finding.of(
            "model.revision",
            "revision %(revision)s is not a commit and can move",
            subject=c.digest,
            revision=repr(c.revision),
        )


def _engine(c: LocalEngine, _: Registry) -> Iterable[Finding]:
    if not _NIX_STORE.match(c.runtime.closure):
        yield Finding.of(
            "engine.closure",
            "closure %(closure)s is not a Nix store path",
            subject=c.digest,
            closure=repr(c.runtime.closure),
        )


def _scorer(c: Scorer, registry: Registry) -> Iterable[Finding]:
    schema = resolve(registry.get, c.expectation_schema, ExpectationSchema).json_schema
    for i, view in enumerate(c.views):
        if not reaches(schema, view.expectation):
            yield Finding.of(
                "view.unreachable",
                "view %(view)s picks %(selector)s from the expectation, but its "
                + "schema has no %(selector)s",
                subject=c.digest,
                view=i,
                selector=repr(view.expectation),
            )


def _where(error: ValidationError | SchemaError) -> str:
    path: Sequence[str | int] = error.absolute_path
    if not path:
        return "at the root"
    tokens = (str(p).replace("~", "~0").replace("/", "~1") for p in path)
    return "at /" + "/".join(tokens)


def _known_draft(draft: JsonValue) -> bool:
    if not isinstance(draft, str):
        return False
    try:
        _ = specification_with(draft)
    except UnknownDialect:
        return False
    return True


def _validator(schema: dict[str, JsonValue]) -> Validator | str:
    draft = schema.get("$schema", "https://json-schema.org/draft/2020-12/schema")
    if not _known_draft(draft):
        return f"$schema {draft!r} names no draft that can be checked"
    cls = validators.validator_for(schema)
    try:
        cls.check_schema(schema)
    except SchemaError as e:
        return f"{_where(e)}: {e.message}"
    return cls(schema)


def _validator_of(
    digest: str, registry: Registry, known: _Validators
) -> Validator | str:
    if digest not in known:
        schema = resolve(registry.get, digest, ExpectationSchema).json_schema
        known[digest] = _validator(schema)
    return known[digest]


def _expectation_schema(
    c: ExpectationSchema, registry: Registry, known: _Validators
) -> Iterable[Finding]:
    match _validator_of(c.digest, registry, known):
        case str() as message:
            yield Finding(
                code="expectation_schema.invalid", message=message, subject=c.digest
            )
        case _:
            pass


def _output(c: Output, _: Registry) -> Iterable[Finding]:
    if c.json_schema is None:
        return
    match _validator(c.json_schema):
        case str() as message:
            yield Finding(
                code="output.schema_invalid", message=message, subject=c.digest
            )
        case _:
            pass


def _expectation(
    c: Expectation, registry: Registry, known: _Validators
) -> Iterable[Finding]:
    validator = _validator_of(c.expectation_schema, registry, known)
    if isinstance(validator, str):
        return
    try:
        errors = list(validator.iter_errors(c.data))
    except Unresolvable as e:
        yield Finding.of(
            "expectation.unchecked",
            "a $ref in the schema can't be resolved: %(ref)s",
            subject=c.digest,
            ref=e.ref,
        )
        return
    error = max(errors, key=relevance, default=None)
    if error is not None:
        more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
        yield Finding(
            code="expectation.invalid",
            message=f"{_where(error)}: {error.message}{more}",
            subject=c.digest,
        )


def _has_ref(node: JsonValue) -> bool:
    match node:
        case {"$ref": str()}:
            return True
        case dict():
            return any(_has_ref(v) for v in node.values())
        case list():
            return any(_has_ref(v) for v in node)
        case _:
            return False


def _tools_with_refs(skeleton: Skeleton) -> list[str]:
    answer = (
        skeleton.contract.name if isinstance(skeleton.contract, ToolOutput) else None
    )
    tools = skeleton.body.get("tools")
    named: list[str] = []
    for t in tools if isinstance(tools, list) else []:
        match t:
            case {"function": {"name": str() as name, "parameters": parameters}} if (
                name != answer and _has_ref(parameters)
            ):
                named.append(name)
            case _:
                pass
    return named


def _choice(choice: JsonValue) -> str:
    match choice:
        case {"function": {"name": str() as name}}:
            return repr(name)
        case str():
            return choice
        case _:
            return "auto"


def asks_to_reason(body: Mapping[str, JsonValue]) -> bool | None:
    """Whether the request asks the model to reason, None where it leaves that to the
    model's default."""
    kwargs = body.get("chat_template_kwargs")
    reasoning = kwargs.get("enable_thinking") if isinstance(kwargs, dict) else None
    effort = body.get("reasoning_effort")
    if reasoning is False or effort == "none":
        return False
    if reasoning is True or effort is not None or "thinking_token_budget" in body:
        return True
    return None


# Provenance: docs/vllm.md, "Required and named tool choices" and "Auto tool choice
# beside a response format", at 0.34, for the tool parsers read there; the others' are
# left unlinted. A parser with a structural tag holds a call to its own syntax, and lets
# auto call beside a response_format, unless the engine sets
# VLLM_ENFORCE_STRICT_TOOL_CALLING off; gemma4 holds required and named to nothing.
_TAGGED_034 = frozenset({"hermes", "qwen3_coder"})
_UNCONSTRAINED_034 = frozenset({"gemma4"})


def _untagged(local: LocalEngine, parser: str | None) -> bool:
    strict = local.env.get("VLLM_ENFORCE_STRICT_TOOL_CALLING", "True")
    return parser in _UNCONSTRAINED_034 or (
        parser in _TAGGED_034 and strict.lower() not in ("true", "1")
    )


# Accommodating for vLLM 0.34, where reasoning_effort sets enable_thinking unless the
# request's chat_template_kwargs do, and the server's --default-chat-template-kwargs
# lie under both (docs/vllm.md, "Reasoning effort").
def _thinks(body: Mapping[str, JsonValue], argv: tuple[str, ...]) -> bool:
    kwargs = body.get("chat_template_kwargs")
    if isinstance(kwargs, dict) and "enable_thinking" in kwargs:
        return kwargs["enable_thinking"] is True
    if (effort := body.get("reasoning_effort")) is not None:
        return effort != "none"
    try:
        defaults = json.loads(
            flag_value(argv, "--default-chat-template-kwargs") or "{}"
        )
    except json.JSONDecodeError:
        return False
    match defaults:
        case {"enable_thinking": True}:
            return True
        case _:
            return False


# Provenance: OpenAI's migration guides for GPT-6.1 and GPT-6.2: Chat Completions takes
# temperature and top_p only without reasoning, and tools of GPT-6 Luna alone, likewise.
def _openai_takes(body: Mapping[str, JsonValue]) -> set[str]:
    takes = {"response_format", "reasoning_effort", "max_completion_tokens"}
    if body.get("reasoning_effort") == "none":
        takes |= {"temperature", "top_p"}
    return takes


def _runtime(
    subject: str, skeleton: Skeleton, engine: Component, by_default: bool | None
) -> Iterable[Finding]:
    constrained = isinstance(skeleton.contract, NativeOutput | ToolOutput)
    if isinstance(engine, RemoteEngine) and engine.dialect == "openai":
        if refused := sorted(skeleton.body.keys() - _openai_takes(skeleton.body)):
            yield Finding.of(
                "openai.settings_refused",
                "OpenAI's API may refuse %(settings)s, which the configuration sends",
                subject=subject,
                settings=", ".join(refused),
            )
        return
    linted = vllm_linted(engine)
    if linted is None:
        if constrained and _has_ref(skeleton.output_schema):
            yield Finding.of(
                "schema.ref_unverified",
                "the schema has $ref, which this engine isn't known to resolve; "
                + "inline_refs@1 removes them",
                subject=subject,
            )
        for name in _tools_with_refs(skeleton):
            yield Finding.of(
                "schema.ref_unverified",
                "the parameters of tool %(tool)s have $ref, which this engine isn't "
                + "known to resolve",
                subject=subject,
                tool=repr(name),
            )
        return

    version, local = linted
    flags = flag_names(local.argv)
    body = skeleton.body
    t = body.get("temperature")
    if isinstance(t, int | float) and 0 < t < 0.01:
        yield Finding.of(
            "vllm.temperature_clamped",
            "vLLM %(version)s raises temperature %(temperature)s to 0.01",
            subject=subject,
            version=version,
            temperature=t,
        )
    if "thinking_token_budget" in body and not flags & REASONING_FLAGS:
        yield Finding.of(
            "vllm.thinking_budget_refused",
            "vLLM %(version)s refuses thinking_token_budget without "
            + "--reasoning-parser or --reasoning-config",
            subject=subject,
            version=version,
        )
    parser = None
    if "tools" in body and not (
        {"--enable-auto-tool-choice", "--tool-call-parser"} <= flags
    ):
        constrained = False
        yield Finding.of(
            "vllm.tools_refused",
            "vLLM %(version)s refuses tool_choice %(choice)s without "
            + "--enable-auto-tool-choice and --tool-call-parser, or doesn't constrain "
            + "it for harmony and Mistral",
            subject=subject,
            version=version,
            choice=_choice(body.get("tool_choice")),
        )
    elif "tools" in body:
        parser = flag_value(local.argv, "--tool-call-parser")
    if (
        isinstance(skeleton.contract, NativeOutput)
        and skeleton.tools
        and (version == "0.24" or _untagged(local, parser))
    ):
        yield Finding.of(
            "vllm.native_tools_uncallable",
            "vLLM %(version)s constrains tool_choice auto to response_format, so no "
            + "tool can be called",
            subject=subject,
            version=version,
        )
    if (
        isinstance(skeleton.contract, ToolOutput)
        and version == "0.34"
        and parser in _UNCONSTRAINED_034
    ):
        constrained = False
        yield Finding.of(
            "vllm.tool_unconstrained",
            "vLLM %(version)s doesn't constrain tool_choice %(choice)s with "
            + "--tool-call-parser=%(parser)s, so the tool may go uncalled",
            subject=subject,
            version=version,
            parser=parser,
            choice=_choice(body.get("tool_choice")),
        )
    unparsed = "--reasoning-parser" not in flags or (
        version == "0.34" and body.get("include_reasoning") is False
    )
    if constrained and unparsed:
        reasons = asks_to_reason(body)
        if reasons is None and "--default-chat-template-kwargs" not in flags:
            reasons = by_default
        if reasons is not False:
            yield Finding.of(
                "vllm.grammar_before_reasoning",
                "vLLM %(version)s constrains from the first token without "
                + "--reasoning-parser or with include_reasoning false, so no reasoning "
                + "comes first",
                level="warning" if reasons else "info",
                subject=subject,
                version=version,
            )
    elif (
        isinstance(skeleton.contract, NativeOutput)
        and version == "0.34"
        and flag_value(local.argv, "--reasoning-parser") == "gemma4"
        and _thinks(body, local.argv)
    ):
        yield Finding.of(
            "vllm.grammar_after_reasoning",
            "vLLM %(version)s constrains only after reasoning with "
            + "--reasoning-parser=gemma4, so an answer without reasoning is unconstrained",
            subject=subject,
            version=version,
        )


def _languages(c: Trial, languages: Languages) -> Iterable[Finding]:
    request = languages(c.skeleton)
    if request is None:
        yield Finding.of(
            "language.unknown",
            "the request's language is unknown",
            level="info",
            subject=c.digest,
        )
        return
    cases = [languages(case) for case in c.cases]
    if unknown := cases.count(None):
        yield Finding.of(
            "language.unknown",
            (
                "the language of %(unknown)s of %(num)s cases is unknown",
                "the language of %(unknown)s of %(num)s cases is unknown",
            ),
            level="info",
            subject=c.digest,
            unknown=unknown,
            num=len(cases),
        )
    other = [lang for lang in cases if lang is not None and lang != request]
    if other:
        yield Finding.of(
            "language.mixed",
            (
                "the request is %(language)s, but %(num)s of %(cases)s cases is "
                + "%(languages)s",
                "the request is %(language)s, but %(num)s of %(cases)s cases are "
                + "%(languages)s",
            ),
            subject=c.digest,
            language=request,
            num=len(other),
            cases=len(cases),
            languages=", ".join(sorted(set(other))),
        )


def _pair(
    subject: str,
    skeleton: str,
    engine: str,
    registry: Registry,
    reasons: Reasons | None,
) -> Iterable[Finding]:
    found = resolve(registry.get, skeleton, Skeleton)
    by_default = None if reasons is None else reasons(engine)
    yield from _runtime(subject, found, registry.get(engine), by_default)


def _made_for(c: Trial | Judge, registry: Registry) -> Iterable[Finding]:
    made = [
        found.facts
        for d in registry
        if isinstance(found := registry.get(d), Compilation)
        and found.skeleton == c.skeleton
    ]
    if not made or None in made:
        return
    models = {resolve(registry.get, f, ModelFacts).model for f in made if f}
    serves = model_of(c.engine if isinstance(c, Trial) else c.model, registry.get).name
    if serves in models:
        return
    worked = display_names(models)
    if isinstance(c, Trial):
        yield Finding.of(
            "trial.engine_unmatched",
            "the skeleton is worked out for %(worked)s, but the engine serves "
            + "%(serves)s",
            subject=c.digest,
            worked=worked,
            serves=serves,
        )
    else:
        yield Finding.of(
            "judge.model_unmatched",
            "the skeleton is worked out for %(worked)s, but the judge's model is "
            + "%(serves)s",
            subject=c.digest,
            worked=worked,
            serves=serves,
        )


def _judge(c: Judge, registry: Registry) -> Iterable[Finding]:
    if resolve(registry.get, c.skeleton, Skeleton).greedy and len(c.seeds) > 1:
        yield Finding.of(
            "judge.greedy_seeds",
            (
                "the judge is greedy, so its %(num)s seeds send the same request",
                "the judge is greedy, so its %(num)s seeds send the same request",
            ),
            subject=c.digest,
            num=len(c.seeds),
        )


def lint(
    registry: Registry,
    digests: Iterable[str] | None = None,
    languages: Languages | None = None,
    reasons: Reasons | None = None,
    engines: Mapping[str, str] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    known: _Validators = {}
    for d in registry if digests is None else digests:
        match registry.get(d):
            case LocalModel() as c:
                findings.extend(_model(c, registry))
            case LocalEngine() as c:
                findings.extend(_engine(c, registry))
            case Scorer() as c:
                findings.extend(_scorer(c, registry))
            case Output() as c:
                findings.extend(_output(c, registry))
            case ExpectationSchema() as c:
                findings.extend(_expectation_schema(c, registry, known))
            case Expectation() as c:
                findings.extend(_expectation(c, registry, known))
            case Trial() as c:
                findings.extend(_pair(d, c.skeleton, c.engine, registry, reasons))
                findings.extend(_made_for(c, registry))
                if languages is not None:
                    findings.extend(_languages(c, languages))
            case Judge() as c:
                if engines is not None and d in engines:
                    engine = engines[d]
                    findings.extend(_pair(d, c.skeleton, engine, registry, reasons))
                findings.extend(_made_for(c, registry))
                findings.extend(_judge(c, registry))
            case _:
                pass
    return findings

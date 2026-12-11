import hashlib
import json
from typing import Literal

import pytest
from pydantic import JsonValue, ValidationError

from chatddx.factors.base import (
    Component,
    Fingerprint,
    StructuralError,
    canonical_bytes,
    resolve,
    sha256_digest,
)
from chatddx.factors.bundle import Bundle, Registry
from chatddx.factors.cases import (
    Appendix,
    Case,
    Vignette,
    clean,
    prepare_case,
)
from chatddx.factors.engine import (
    LocalEngine,
    RemoteEngine,
    RemoteModel,
    check_chat_template,
    model_of,
    served_model_name,
)
from chatddx.factors.facts import (
    Level,
    ModelFacts,
    ReasoningFacts,
    Refusal,
    SamplingFacts,
    SamplingValues,
    Writes,
)
from chatddx.factors.kinds import BY_KIND, KINDS, parse_component
from chatddx.factors.lint import lint
from chatddx.factors.request import (
    MANAGED_KEYS,
    OUTPUT_KEYS,
    AppendixLayout,
    Compilation,
    CompiledContract,
    CompiledText,
    Example,
    FewShot,
    Insert,
    Instructions,
    Message,
    NativeOutput,
    Output,
    OutputContract,
    Passthrough,
    Prompt,
    Reasoning,
    Recipe,
    Run,
    Sampling,
    SchemaShown,
    Segment,
    Skeleton,
    Slot,
    TextOutput,
    Tool,
    ToolOutput,
    Toolset,
    Translations,
    compile_request,
    compiled,
    fitted,
    landings,
    next_request,
    remapped,
    texts,
    traced,
    translated,
    untranslated,
)
from chatddx.factors.response import ToolCall, tool_calls
from chatddx.factors.scoring import (
    Expectation,
    ExpectationSchema,
    Judge,
    JudgeEngine,
    Scorer,
    Scoring,
    View,
    fill_text,
)
from chatddx.factors.test.sample import (
    KEY,
    RIG,
    SHA,
    fp,
    generation_recipe,
    generation_skeleton,
    local_engine,
    remote_engine,
    world,
)
from chatddx.factors.trial import (
    Canary,
    Execution,
    Trial,
    suggest_seeds,
)
from chatddx.test.helpers import registry

__all__ = ["registry"]


def test_digest_is_stable_and_order_independent(reg: Registry) -> None:
    a = local_engine(reg)
    b = LocalEngine.model_validate(json.loads(a.model_dump_json()))
    assert a.digest == b.digest
    assert a.digest.startswith("sha256:")
    assert json.loads(a.canonical)["v"] == 1


def test_copies_are_built_anew() -> None:
    original = Sampling(temperature=0.5)
    _ = original.digest
    copy = original.model_copy(update={"temperature": 0.9})
    assert copy.digest == Sampling(temperature=0.9).digest != original.digest
    greedy = Sampling(temperature=0.5, top_p=0.9).model_copy(update={"temperature": 0})
    assert greedy == Sampling(temperature=0)
    with pytest.raises(ValidationError):
        _ = Trial(
            skeleton="sha256:" + SHA,
            engine="sha256:" + SHA,
            cases=("sha256:" + SHA,),
            seeds=(1,),
        ).model_copy(update={"seeds": (1, 1)})


def test_defaults_are_omitted_from_canonical_form() -> None:
    doc = json.loads(Sampling(temperature=0.5).canonical)
    assert doc == {"kind": "chunk.sampling", "temperature": 0.5, "v": 1}


def test_adding_a_defaulted_field_keeps_digests() -> None:
    class Old(Component):
        kind: Literal["test.evolve.old"] = "test.evolve.old"
        a: int

    class New(Component):
        kind: Literal["test.evolve.new"] = "test.evolve.new"
        a: int
        b: int | None = None

    old, new = json.loads(Old(a=1).canonical), json.loads(New(a=1).canonical)
    assert {k: v for k, v in old.items() if k != "kind"} == {
        k: v for k, v in new.items() if k != "kind"
    }
    with pytest.raises(
        StructuralError, match="unknown component kind 'test.evolve.old'"
    ):
        _ = parse_component(Old(a=1).canonical)


def subclasses(cls: type[Component]) -> set[type[Component]]:
    found = set(cls.__subclasses__())
    return found.union(*(subclasses(c) for c in found))


def test_every_kind_defined_is_written_down() -> None:
    defined = {
        c
        for c in subclasses(Component)
        if c.__module__.startswith("chatddx.factors.") and ".test." not in c.__module__
    }
    assert set(KINDS) == defined
    assert len(BY_KIND) == len(KINDS)


def test_json_data_keeps_its_order(reg: Registry) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "diagnosis": {"type": "string"},
            "critical": {"type": "boolean"},
        },
    }
    recipe = Recipe(
        model=local_engine(reg).model,
        prompt=reg.add(Prompt(segments=(Slot(slot="vignette"),))),
        output=reg.add(Output(contract=NativeOutput(), json_schema=schema)),
        sampling=reg.add(Sampling()),
    )
    skeleton = compile_request(recipe, reg.get)
    stored = Registry().add_raw(skeleton.digest, skeleton.canonical)
    assert isinstance(stored, Skeleton)
    assert json.dumps(stored.output_schema) == json.dumps(schema)
    flipped: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "critical": {"type": "boolean"},
            "diagnosis": {"type": "string"},
        },
    }
    assert Output(contract=NativeOutput(), json_schema=flipped).digest != recipe.output


def test_settings_carry_no_order(reg: Registry) -> None:
    skeleton = generation_skeleton(reg)
    flipped = Skeleton.model_validate(
        {**skeleton.model_dump(), "body": dict(reversed(skeleton.body.items()))}
    )
    assert flipped.digest == skeleton.digest
    kwargs: dict[str, JsonValue] = {"enable_thinking": False, "budget": 1}
    assert (
        Reasoning(chat_template_kwargs=kwargs).digest
        == Reasoning(chat_template_kwargs=dict(reversed(kwargs.items()))).digest
    )


def test_bytes_with_sorted_keys_keep_their_digest(reg: Registry) -> None:
    _ = world(reg)
    for digest in reg:
        doc = json.loads(reg.get(digest).canonical)
        raw = json.dumps(
            doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        assert parse_component(raw).canonical == raw


def test_stored_bytes_decide_the_digest(reg: Registry) -> None:
    engine = local_engine(reg)
    raw = canonical_bytes({**json.loads(engine.canonical), "api": "chat.completions"})
    digest = sha256_digest(raw)
    components = {d: reg.get(d).canonical.decode() for d in reg} | {
        digest: raw.decode()
    }
    bundle = Bundle(generator=RIG, roots=(digest,), components=components)
    loaded, findings = bundle.load()
    assert [(f.code, f.subject) for f in findings] == [
        ("bundle.recanonicalized", digest)
    ]
    stored = loaded.get(digest)
    assert isinstance(stored, LocalEngine)
    assert stored.canonical == raw
    assert stored.digest == digest != engine.digest


def test_a_component_stored_at_an_older_version_is_upgraded_keeping_its_digest(
    reg: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = local_engine(reg)
    v = LocalEngine.schema_version
    renamed = json.loads(engine.canonical)
    renamed["machine"] = renamed.pop("hardware")
    raw = canonical_bytes(renamed)

    def up(doc: dict[str, object]) -> dict[str, object]:
        doc["hardware"] = doc.pop("machine")
        return doc

    monkeypatch.setattr(LocalEngine, "schema_version", v + 1)
    monkeypatch.setattr(LocalEngine, "upgrades", {v: up})
    stored = Registry().add_raw(sha256_digest(raw), raw)

    assert isinstance(stored, LocalEngine) and stored.hardware == engine.hardware
    assert stored.canonical == raw and stored.digest == sha256_digest(raw)
    assert json.loads(canonical_bytes(stored.canonical_doc()))["v"] == v + 1
    monkeypatch.setattr(LocalEngine, "upgrades", {})
    with pytest.raises(StructuralError, match=f"v{v} is not readable by v{v + 1}"):
        _ = Registry().add_raw(sha256_digest(raw), raw)


def test_components_refuse_what_the_store_cannot_hold() -> None:
    with pytest.raises(ValidationError, match="U\\+0000"):
        _ = Appendix(
            vignette=Vignette(source="s", id="alice", fingerprint=fp("v")), text="a\0"
        )
    with pytest.raises(ValidationError, match="U\\+0000"):
        _ = Passthrough(body={"min_tokens\0": 1})
    _ = Prompt(segments=("\\u0000 ", Slot(slot="vignette")))


def test_references_come_from_field_types(reg: Registry) -> None:
    ids = world(reg)
    trial = reg.get(ids["trial"])
    paths = {site.path: site.kinds for site in trial.refs()}
    assert paths == {
        "/skeleton": ("skeleton",),
        "/engine": ("engine.local", "engine.remote"),
        "/cases/0": ("case",),
    }


def test_greedy_drops_sampling_noise() -> None:
    assert (
        Sampling(temperature=0, top_p=0.9, top_k=5).digest
        == Sampling(temperature=0).digest
    )
    skeleton = Skeleton(
        messages=(Message(role="user", content=(Slot(slot="vignette"),)),),
        body={"temperature": 0, "min_p": 0.1},
        contract=CompiledText(),
    )
    assert "min_p" not in skeleton.body
    body = skeleton.render(model="m", seed=42, fills={"vignette": "x"})
    assert "seed" not in body


def test_a_slot_without_a_fill_is_named() -> None:
    skeleton = Skeleton(
        messages=(Message(role="user", content=(Slot(slot="vignette"),)),),
        contract=CompiledText(),
    )
    with pytest.raises(StructuralError, match=r"no fill for slots \['vignette'\]"):
        _ = skeleton.render(model="m", seed=None, fills={"appendices": ""})


def test_compile_and_render(reg: Registry) -> None:
    skeleton = generation_skeleton(reg)
    assert skeleton.messages[0].content == (
        "You are an emergency physician.\n\nAnswer in JSON.",
    )
    assert skeleton.body["chat_template_kwargs"] == {"enable_thinking": False}
    assert skeleton.body["stop"] == ["</ddx>"]
    assert skeleton.body["max_completion_tokens"] == 1024
    assert skeleton.output_schema == {
        "type": "object",
        "properties": {"ddx": {"type": "array"}},
    }
    appendices = skeleton.appendix_layout.join(["Troponin 80 ng/L."])
    body = skeleton.render(
        model="served",
        seed=3,
        fills={"vignette": "{{not a template}}", "appendices": appendices},
    )
    assert body["seed"] == 3
    assert body["return_token_ids"] is True
    assert body["messages"] == [
        {
            "role": "system",
            "content": "You are an emergency physician.\n\nAnswer in JSON.",
        },
        {
            "role": "user",
            "content": "Case:\n{{not a template}}\n\nTroponin 80 ng/L.\n\nDifferential?",
        },
    ]


def test_a_canary_renders_its_literal_request() -> None:
    question: dict[str, JsonValue] = {"role": "user", "content": "2+2?"}
    seeded = Canary(messages=(question,), body={"temperature": 0.7}, seed=0)
    assert seeded.render(model="served") == {
        "model": "served",
        "messages": [question],
        "temperature": 0.7,
        "seed": 0,
        "return_token_ids": True,
    }
    unseeded = Canary(messages=(question,)).render(
        model="served", return_token_ids=False
    )
    assert unseeded == {"model": "served", "messages": [question]}
    with pytest.raises(ValidationError, match="canary body may not set"):
        _ = Canary(messages=(question,), body={"seed": 1})


def test_outputs_show_their_schema_where_it_isn_t_held_or_always(
    reg: Registry,
) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "diagnosis": {"type": "string"},
            "critical": {"type": "boolean"},
        },
    }
    shown = json.dumps(schema, indent=2, ensure_ascii=False)
    guidance = (
        "List the diagnoses.",
        Insert(insert="schema", before="\n\nAnswer with JSON matching:\n\n"),
    )
    prompt = reg.add(Prompt(segments=(Slot(slot="vignette"),)))
    sampling = reg.add(Sampling())

    def told(contract: OutputContract, schema_shown: SchemaShown) -> Skeleton:
        output = Output(
            contract=contract,
            json_schema=schema,
            guidance=guidance,
            schema_shown=schema_shown,
        )
        recipe = Recipe(
            model=local_engine(reg).model,
            prompt=prompt,
            output=reg.add(output),
            sampling=sampling,
        )
        return compile_request(recipe, reg.get)

    bare = ("List the diagnoses.",)
    asked = (f"List the diagnoses.\n\nAnswer with JSON matching:\n\n{shown}",)
    native, tool, text = NativeOutput(), ToolOutput(name="answer"), TextOutput()
    assert told(native, "unheld").messages[0].content == bare
    assert told(tool, "unheld").messages[0].content == bare
    assert told(text, "unheld").messages[0].content == asked
    assert told(native, "always").messages[0].content == asked
    assert told(tool, "always").messages[0].content == asked
    assert told(text, "always").messages[0].content == asked
    assert told(native, "unheld").output_schema == schema
    assert told(text, "unheld").body == {}


def test_an_output_stored_showing_its_schema_shows_it_always() -> None:
    def stored(guidance: JsonValue) -> bytes:
        doc = {
            "contract": {"kind": "native"},
            "guidance": guidance,
            "json_schema": {"type": "object"},
            "kind": "chunk.output",
            "v": 1,
        }
        return json.dumps(doc).encode()

    inserted = parse_component(stored(["Answer with:\n\n", {"insert": "schema"}]))
    assert isinstance(inserted, Output)
    assert inserted.schema_shown == "always"
    plain = parse_component(stored("List the diagnoses."))
    assert isinstance(plain, Output)
    assert plain.schema_shown == "unheld"


def test_schema_inserts_are_checked() -> None:
    schema: dict[str, JsonValue] = {"type": "object"}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _ = Output.model_validate(
            {"contract": {"kind": "text", "json_schema": schema}, "json_schema": schema}
        )
    with pytest.raises(ValidationError, match="native contracts need json_schema"):
        _ = Output(contract=NativeOutput())
    with pytest.raises(ValidationError, match="only an output with a schema"):
        _ = Output(contract=TextOutput(), guidance=(Insert(insert="schema"),))
    with pytest.raises(ValidationError, match="used more than once"):
        _ = Output(
            contract=NativeOutput(),
            json_schema=schema,
            guidance=(Insert(insert="schema"), "\n", Insert(insert="schema")),
        )
    text = Output(contract=TextOutput(), guidance="Answer in JSON.")
    split = Output(contract=TextOutput(), guidance=("Answer ", "", "in JSON."))
    assert split.guidance == "Answer in JSON."
    assert split.digest == text.digest
    assert json.loads(text.canonical)["guidance"] == "Answer in JSON."


def test_output_guidance_goes_where_it_is_inserted(reg: Registry) -> None:
    guided = reg.add(Output(contract=TextOutput(), guidance="Answer in JSON."))
    unguided = reg.add(Output(contract=TextOutput()))
    sampling = reg.add(Sampling())
    case = reg.add(Prompt(segments=(Slot(slot="vignette"),)))
    first = reg.add(
        Instructions(text=(Insert(insert="output_guidance", after="\n\n"), "Be terse."))
    )

    def system_and_user(
        instructions: str | None, prompt: str, output: str
    ) -> list[tuple[Segment, ...]]:
        recipe = Recipe(
            model=local_engine(reg).model,
            instructions=instructions,
            prompt=prompt,
            output=output,
            sampling=sampling,
        )
        return [m.content for m in compile_request(recipe, reg.get).messages]

    assert system_and_user(first, case, guided) == [
        ("Answer in JSON.\n\nBe terse.",),
        (Slot(slot="vignette"),),
    ]
    assert system_and_user(first, case, unguided) == [
        ("Be terse.",),
        (Slot(slot="vignette"),),
    ]

    last = reg.add(
        Prompt(
            segments=(
                "Case: ",
                Slot(slot="vignette"),
                Insert(insert="output_guidance", before="\n\n"),
                "\n\nDifferential?",
            )
        )
    )
    terse = reg.add(Instructions(text="Be terse."))
    assert system_and_user(terse, last, guided) == [
        ("Be terse.",),
        ("Case: ", Slot(slot="vignette"), "\n\nAnswer in JSON.\n\nDifferential?"),
    ]
    assert system_and_user(None, last, unguided) == [
        ("Case: ", Slot(slot="vignette"), "\n\nDifferential?"),
    ]
    assert system_and_user(terse, case, guided) == [
        ("Be terse.\n\nAnswer in JSON.",),
        (Slot(slot="vignette"),),
    ]

    with pytest.raises(StructuralError, match="both the instructions and the prompt"):
        _ = system_and_user(first, last, guided)


def test_a_traced_request_says_where_each_run_of_text_came_from(reg: Registry) -> None:
    schema: dict[str, JsonValue] = {"type": "object", "description": "The answer"}
    recipe = Recipe(
        model=local_engine(reg).model,
        instructions=reg.add(Instructions(text="Be terse.")),
        prompt=reg.add(
            Prompt(
                segments=(
                    "Case: ",
                    Slot(slot="vignette"),
                    Insert(insert="output_guidance", before="\n\n"),
                )
            )
        ),
        output=reg.add(
            Output(
                contract=NativeOutput(),
                json_schema=schema,
                guidance=("Answer as ", Insert(insert="schema")),
                schema_shown="always",
            )
        ),
        sampling=reg.add(Sampling()),
        translations=reg.add(
            Translations(
                into={"sv": {"Be terse.": "Var kortfattad.", "Case: ": "Fall: "}}
            )
        ),
    )
    whole = traced(recipe, reg.get)
    assert whole.skeleton == compile_request(recipe, reg.get)
    system, user = whole.messages
    assert [(r.text, r.origin) for r in system.runs if isinstance(r, Run)] == [
        ("Be terse.", "instructions")
    ]
    shown = json.dumps(schema, indent=2, ensure_ascii=False)
    assert [(r.text, r.origin) if isinstance(r, Run) else r for r in user.runs] == [
        ("Case: ", "prompt"),
        Slot(slot="vignette"),
        ("\n\n", "prompt"),
        ("Answer as ", "output_guidance"),
        (shown, "output_schema"),
    ]
    assert whole.appendix_layout[1] == Run(text="\n\n", origin="appendix_layout")

    with pytest.raises(StructuralError, match="no translation into sv"):
        _ = traced(recipe, reg.get, into="sv")
    partly = traced(recipe, reg.get, into="sv", partly=True)
    marked = [
        (r.text, r.untranslated)
        for m in partly.messages
        for r in m.runs
        if isinstance(r, Run)
    ]
    assert marked == [
        ("Var kortfattad.", False),
        ("Fall: ", False),
        ("\n\n", False),
        ("Answer as ", True),
        (shown, True),
    ]
    assert traced(recipe, reg.get, into="de", partly=True).messages[0].runs[0] == Run(
        text="Be terse.", origin="instructions", untranslated=True
    )


def test_inserts_are_checked_per_chunk() -> None:
    with pytest.raises(ValidationError, match=r"cannot use inserts schema\b"):
        _ = Instructions(text=(Insert(insert="schema"),))
    with pytest.raises(ValidationError, match="cannot use inserts"):
        _ = Output(contract=TextOutput(), guidance=(Insert(insert="output_guidance"),))
    with pytest.raises(ValidationError, match="used more than once"):
        _ = Prompt(
            segments=(
                Insert(insert="output_guidance"),
                Slot(slot="vignette"),
                Insert(insert="output_guidance"),
            )
        )
    assert (
        Instructions(text=("Be ", "terse.")).digest
        == Instructions(text="Be terse.").digest
    )


def test_few_shot_developer_role_and_budgets(reg: Registry) -> None:
    recipe = Recipe(
        model=local_engine(reg).model,
        instructions=reg.add(Instructions(role="developer", text="Be terse.")),
        few_shot=reg.add(
            FewShot(
                messages=(
                    Example(role="user", content="Fever and rash."),
                    Example(role="assistant", content='{"ddx": ["measles"]}'),
                )
            )
        ),
        prompt=reg.add(Prompt(segments=(Slot(slot="vignette"),))),
        output=reg.add(Output(contract=TextOutput())),
        sampling=reg.add(
            Sampling(temperature=0, max_output_tokens=64, max_tokens_key="max_tokens")
        ),
        reasoning=reg.add(Reasoning(effort="low", thinking_token_budget=256)),
    )
    skeleton = compile_request(recipe, reg.get)
    assert [m.role for m in skeleton.messages] == [
        "developer",
        "user",
        "assistant",
        "user",
    ]
    assert skeleton.body == {
        "temperature": 0.0,
        "max_tokens": 64,
        "reasoning_effort": "low",
        "thinking_token_budget": 256,
    }


def test_passthrough_keeps_to_engine_extras(reg: Registry) -> None:
    for key in (
        "temperature",
        "max_tokens",
        "chat_template_kwargs",
        "chat_template",
        "structured_outputs",
        "return_prompt_text",
        "prompt_logprobs",
        "seed",
        "tools",
    ):
        with pytest.raises(ValidationError, match="may not set"):
            _ = Passthrough(body={key: 1})
    extras = reg.add(Passthrough(body={"min_tokens": 8, "ignore_eos": False}))
    recipe = generation_recipe(reg).model_copy(update={"passthrough": extras})
    skeleton = compile_request(recipe, reg.get)
    assert (skeleton.body["min_tokens"], skeleton.body["ignore_eos"]) == (8, False)

    meta = {"kind", "max_output_tokens", "max_tokens_key", "recommended"}
    assert set(Sampling.model_fields) - meta <= MANAGED_KEYS
    assert set(Reasoning.model_fields) == {
        "kind",
        "effort",
        "thinking_token_budget",
        "chat_template_kwargs",
        "level",
    }
    reasoning = reg.add(
        Reasoning(
            effort="low", thinking_token_budget=64, chat_template_kwargs={"a": True}
        )
    )
    answer = reg.add(
        Output(contract=ToolOutput(name="answer"), json_schema={"type": "object"})
    )
    for key in ("max_completion_tokens", "max_tokens"):
        sampling = Sampling(
            temperature=0.5,
            top_p=0.9,
            top_k=5,
            min_p=0.1,
            presence_penalty=0.1,
            frequency_penalty=0.1,
            repetition_penalty=1.1,
            stop=("x",),
            max_output_tokens=8,
            max_tokens_key=key,
        )
        for output in (recipe.output, answer):
            everything = recipe.model_copy(
                update={
                    "passthrough": None,
                    "sampling": reg.add(sampling),
                    "reasoning": reasoning,
                    "output": output,
                    "toolset": reg.add(Toolset(tools=(web_search(reg),))),
                }
            )
            body = compile_request(everything, reg.get).body
            assert set(body) <= MANAGED_KEYS | OUTPUT_KEYS


def test_skeleton_structure_is_enforced() -> None:
    user = Message(role="user", content=(Slot(slot="vignette"),))
    with pytest.raises(ValidationError, match="may not set"):
        _ = Skeleton(messages=(user,), body={"seed": 1}, contract=CompiledText())
    with pytest.raises(ValidationError, match=r"need slots vignette\b"):
        _ = Skeleton(
            messages=(Message(role="user", content=("hi",)),), contract=CompiledText()
        )
    with pytest.raises(ValidationError, match="cannot use slots"):
        _ = Skeleton(
            messages=(
                Message(
                    role="user",
                    content=(Slot(slot="vignette"), Slot(slot="completion")),
                ),
            ),
            contract=CompiledText(),
        )
    with pytest.raises(ValidationError, match="native contract"):
        _ = Skeleton(messages=(user,), contract=NativeOutput())
    with pytest.raises(ValidationError, match="exactly one tool"):
        _ = Skeleton(
            messages=(user,),
            body={
                "tools": [{"type": "function", "function": {"name": "a"}}],
                "tool_choice": "required",
            },
            contract=ToolOutput(name="b"),
        )
    with pytest.raises(ValidationError, match="described as"):
        _ = Skeleton(
            messages=(user,),
            body={
                "tools": [{"type": "function", "function": {"name": "a"}}],
                "tool_choice": "required",
            },
            contract=ToolOutput(name="a", description="Answer here."),
        )


def test_malformed_skeleton_bodies_are_validation_errors() -> None:
    user = Message(role="user", content=(Slot(slot="vignette"),))
    with pytest.raises(ValidationError, match="needs a function with a name"):
        _ = Skeleton(
            messages=(user,),
            body={"tools": [{"type": "function"}], "tool_choice": "required"},
            contract=ToolOutput(name="a"),
        )
    with pytest.raises(ValidationError, match="tools must be a list"):
        _ = Skeleton(
            messages=(user,),
            body={"tools": {"name": "a"}, "tool_choice": "required"},
            contract=ToolOutput(name="a"),
        )
    with pytest.raises(ValidationError, match="native contract needs its schema"):
        _ = Skeleton(
            messages=(user,),
            body={"response_format": {"type": "json_object"}},
            contract=NativeOutput(),
        )
    with pytest.raises(ValidationError, match="tool contract needs its schema"):
        _ = Skeleton(
            messages=(user,),
            body={
                "tools": [{"type": "function", "function": {"name": "a"}}],
                "tool_choice": {"type": "function", "function": {"name": "a"}},
            },
            contract=ToolOutput(name="a"),
        )


def test_seeds_are_distinct() -> None:
    with pytest.raises(ValidationError, match="duplicates"):
        _ = Judge(skeleton="sha256:" + SHA, model="sha256:" + SHA, seeds=(1, 1))
    with pytest.raises(ValidationError, match="duplicates"):
        _ = Trial(
            skeleton="sha256:" + SHA,
            engine="sha256:" + SHA,
            cases=("sha256:" + SHA,),
            seeds=(1, 1),
        )


def test_schema_ops_inline_refs(reg: Registry) -> None:
    authored: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "diagnoses": {"type": "array", "items": {"$ref": "#/$defs/Diagnosis"}},
            "worst": {"$ref": "#/$defs/Diagnosis", "description": "The worst one."},
            "odd": {"$ref": "#/$defs/a~1b"},
            "first": {"$ref": "#/properties/diagnoses/items"},
        },
        "$defs": {
            "Diagnosis": {
                "type": "object",
                "description": "A diagnosis.",
                "properties": {"name": {"type": "string"}},
            },
            "a/b": {"type": "string"},
        },
    }
    diagnosis: dict[str, JsonValue] = {
        "type": "object",
        "description": "A diagnosis.",
        "properties": {"name": {"type": "string"}},
    }
    inlined: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "diagnoses": {"type": "array", "items": diagnosis},
            "worst": {**diagnosis, "description": "The worst one."},
            "odd": {"type": "string"},
            "first": diagnosis,
        },
    }
    ops: tuple[Literal["inline_refs@1"], ...] = ("inline_refs@1",)
    prompt = reg.add(Prompt(segments=(Slot(slot="vignette"),)))
    sampling = reg.add(Sampling())

    def compiled(output: Output) -> Skeleton:
        return compile_request(
            Recipe(
                model=local_engine(reg).model,
                prompt=prompt,
                output=reg.add(output),
                sampling=sampling,
            ),
            reg.get,
        )

    shown = (Insert(insert="schema"),)
    for contract in (NativeOutput(), ToolOutput(name="final_result")):
        skeleton = compiled(
            Output(
                contract=contract,
                json_schema=authored,
                guidance=shown,
                schema_shown="always",
                schema_ops=ops,
            )
        )
        assert json.dumps(skeleton.output_schema) == json.dumps(inlined)
        assert skeleton.messages[0].content == (
            json.dumps(inlined, indent=2, ensure_ascii=False),
        )
    text = compiled(
        Output(
            contract=TextOutput(),
            json_schema=authored,
            guidance=shown,
            schema_ops=ops,
        )
    )
    assert json.dumps(text.output_schema) == json.dumps(inlined)
    kept = compiled(Output(contract=NativeOutput(), json_schema=authored))
    assert kept.output_schema == authored


def test_schema_ops_are_checked() -> None:
    ops: tuple[Literal["inline_refs@1"], ...] = ("inline_refs@1",)

    def output(schema: dict[str, JsonValue]) -> Output:
        return Output(contract=NativeOutput(), json_schema=schema, schema_ops=ops)

    with pytest.raises(ValidationError, match="refers to itself"):
        _ = output(
            {
                "type": "object",
                "properties": {"next": {"$ref": "#/$defs/Node"}},
                "$defs": {"Node": {"properties": {"next": {"$ref": "#/$defs/Node"}}}},
            }
        )
    with pytest.raises(ValidationError, match="outside the schema"):
        _ = output({"$ref": "https://example.org/schema.json"})
    with pytest.raises(ValidationError, match="refers to nothing"):
        _ = output({"$ref": "#/$defs/Missing"})
    with pytest.raises(ValidationError, match="need a schema"):
        _ = Output(contract=TextOutput(), schema_ops=ops)
    with pytest.raises(ValidationError, match="duplicates"):
        _ = Output(
            contract=NativeOutput(),
            json_schema={"type": "object"},
            schema_ops=("inline_refs@1", "inline_refs@1"),
        )
    plain = Output(contract=NativeOutput(), json_schema={"type": "object"})
    assert "schema_ops" not in json.loads(plain.canonical)


def test_tool_contracts_carry_a_description(reg: Registry) -> None:
    schema: dict[str, JsonValue] = {"type": "object"}
    described = ToolOutput(name="final_result", description="Answer by calling this.")
    skeleton = compile_request(
        Recipe(
            model=local_engine(reg).model,
            prompt=reg.add(Prompt(segments=(Slot(slot="vignette"),))),
            output=reg.add(
                Output(contract=described, json_schema=schema, guidance="Use the tool.")
            ),
            sampling=reg.add(Sampling()),
        ),
        reg.get,
    )
    assert json.dumps(skeleton.body["tools"]) == json.dumps(
        [
            {
                "type": "function",
                "function": {
                    "name": "final_result",
                    "description": "Answer by calling this.",
                    "parameters": schema,
                },
            }
        ]
    )
    assert skeleton.contract == described
    assert json.loads(ToolOutput(name="final_result").model_dump_json()) == {
        "kind": "tool",
        "name": "final_result",
        "description": None,
    }
    assert (
        "description"
        not in json.loads(
            Output(contract=ToolOutput(name="a"), json_schema=schema).canonical
        )["contract"]
    )
    with pytest.raises(ValidationError, match="at least 1 character"):
        _ = ToolOutput(name="a", description="")


def test_translations_apply_at_compile_time(reg: Registry) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "title": "Plan",
        "properties": {
            "urgency": {
                "type": "string",
                "enum": ["high", "low"],
                "description": "How urgent.",
            },
            "description": {"type": "string", "description": "Free text."},
        },
    }
    recipe = Recipe(
        model=local_engine(reg).model,
        instructions=reg.add(
            Instructions(
                text=(
                    "You are an emergency physician.",
                    Insert(insert="output_guidance", before="\n\n"),
                )
            )
        ),
        few_shot=reg.add(
            FewShot(
                messages=(
                    Example(role="user", content="Chest pain."),
                    Example(role="assistant", content="ACS."),
                )
            )
        ),
        prompt=reg.add(Prompt(segments=("Case:\n", Slot(slot="vignette")))),
        output=reg.add(
            Output(
                contract=ToolOutput(name="plan", description="The plan."),
                json_schema=schema,
                guidance=("Answer with:\n\n", Insert(insert="schema")),
                schema_shown="always",
            )
        ),
        sampling=reg.add(Sampling(temperature=0)),
        appendix_layout=AppendixLayout(before="\n\nLabs:\n"),
    )
    assert texts(recipe, reg.get) == {
        "instructions": ("You are an emergency physician.",),
        "few_shot": ("Chest pain.", "ACS."),
        "prompt": ("Case:\n",),
        "output": (
            "Answer with:\n\n",
            "Plan",
            "How urgent.",
            "Free text.",
            "The plan.",
        ),
        "appendix_layout": ("\n\nLabs:\n",),
    }
    swedish = {
        "You are an emergency physician.": "Du är akutläkare.",
        "Chest pain.": "Bröstsmärta.",
        "ACS.": "AKS.",
        "Case:\n": "Fall:\n",
        "Answer with:\n\n": "Svara med:\n\n",
        "Plan": "Vårdplan",
        "How urgent.": "Hur brådskande.",
        "Free text.": "Fritext.",
        "The plan.": "Planen.",
        "\n\nLabs:\n": "\n\nLabb:\n",
    }
    assert {t for found in texts(recipe, reg.get).values() for t in found} == set(
        swedish
    )
    german = {text: f"[de] {text}" for text in swedish if text != "ACS."}
    bilingual = recipe.model_copy(
        update={
            "translations": reg.add(Translations(into={"sv": swedish, "de": german}))
        }
    )
    assert compile_request(bilingual, reg.get) == compile_request(recipe, reg.get)
    skeleton = compile_request(bilingual, reg.get, into="sv")
    system, user, assistant, prompt = skeleton.messages
    assert system.content[0] == (
        "Du är akutläkare.\n\nSvara med:\n\n"
        + json.dumps(skeleton.output_schema, indent=2, ensure_ascii=False)
    )
    assert (user.content, assistant.content) == (("Bröstsmärta.",), ("AKS.",))
    assert prompt.content == ("Fall:\n", Slot(slot="vignette"))
    assert skeleton.appendix_layout.before == "\n\nLabb:\n"
    assert skeleton.output_schema == {
        "type": "object",
        "title": "Vårdplan",
        "properties": {
            "urgency": {
                "type": "string",
                "enum": ["high", "low"],
                "description": "Hur brådskande.",
            },
            "description": {"type": "string", "description": "Fritext."},
        },
    }
    tools = skeleton.body["tools"]
    assert isinstance(tools, list) and isinstance(tools[0], dict)
    assert tools[0]["function"] == {
        "name": "plan",
        "description": "Planen.",
        "parameters": skeleton.output_schema,
    }

    assert list(translated(bilingual, reg.get)) == ["de", "sv"]
    assert (translated(recipe, reg.get), untranslated(bilingual, reg.get, "sv")) == (
        {},
        (),
    )
    assert untranslated(bilingual, reg.get, "de") == ("ACS.",)
    assert untranslated(recipe, reg.get, "sv") == tuple(sorted(swedish))
    with pytest.raises(StructuralError, match="no translation into de for 'ACS.'"):
        _ = compile_request(bilingual, reg.get, into="de")
    for into in ("fi", "en"):
        with pytest.raises(StructuralError, match=f"no translations into {into}$"):
            _ = compile_request(bilingual, reg.get, into=into)
    with pytest.raises(StructuralError, match="no translations into sv"):
        _ = compile_request(recipe, reg.get, into="sv")
    refused: list[dict[str, dict[str, str]]] = [
        {},
        {"sv": {}},
        {"sv": {"  ": "x"}},
        {"sv": {"Plan": ""}},
        {"Swedish": {"Plan": "Vårdplan"}},
    ]
    for into in refused:
        with pytest.raises(ValidationError):
            _ = Translations.model_validate({"into": into})


def test_a_compilation_says_the_language_it_compiled_into(reg: Registry) -> None:
    _ = world(reg)
    base = generation_recipe(reg)
    needed = untranslated(base, reg.get, "sv")
    swedish = Translations(into={"sv": {t: f"[sv] {t}" for t in needed}})
    recipe = base.model_copy(update={"translations": reg.add(swedish)})
    skeleton, compilation = compiled(recipe, reg.get, RIG, into="sv")
    assert (compilation.into, compilation.skeleton) == ("sv", skeleton.digest)
    assert skeleton != compile_request(recipe, reg.get)
    assert compiled(recipe, reg.get, RIG)[1].into is None
    elsewhere = compilation.model_copy(update={"into": "de"})
    assert elsewhere.cross_check(reg.get) == ["the recipe has no translations into de"]


def web_search(reg: Registry) -> str:
    return reg.add(
        Tool(
            name="web_search",
            description="Search the web.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look up."}
                },
                "required": ["query"],
            },
            entry_point="chatddx_tools.web:search",
            version=1,
        )
    )


def test_tools_compile_into_the_request(reg: Registry) -> None:
    web = web_search(reg)
    tools = reg.add(Toolset(tools=(web,), guidance="Search when unsure.", max_rounds=3))
    base = generation_recipe(reg).model_copy(update={"toolset": tools})
    web_function: dict[str, JsonValue] = {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web.",
            "parameters": resolve(reg.get, web, Tool).parameters,
        },
    }

    native = compile_request(base, reg.get)
    assert (native.tools, native.max_rounds) == ((web,), 3)
    assert native.messages[0].content == (
        "You are an emergency physician.\n\nAnswer in JSON.\n\nSearch when unsure.",
    )
    assert native.body["tools"] == [web_function]
    assert native.body["tool_choice"] == "auto"
    assert "response_format" in native.body

    answer = reg.add(
        Output(
            contract=ToolOutput(name="answer", description="Give the answer."),
            json_schema={"type": "object"},
        )
    )
    tool = compile_request(base.model_copy(update={"output": answer}), reg.get)
    tool_list = tool.body["tools"]
    assert isinstance(tool_list, list)
    assert tool_list[0] == web_function
    assert tool.body["tool_choice"] == "required"
    assert tool.output_schema == {"type": "object"}

    text = reg.add(Output(contract=TextOutput()))
    plain = compile_request(base.model_copy(update={"output": text}), reg.get)
    assert (plain.body["tools"], plain.body["tool_choice"]) == ([web_function], "auto")

    placed = reg.add(
        Prompt(
            segments=(
                "Case:\n",
                Slot(slot="vignette"),
                Insert(insert="tool_guidance", before="\n\n"),
            )
        )
    )
    inserted = compile_request(base.model_copy(update={"prompt": placed}), reg.get)
    assert inserted.messages[-1].content == (
        "Case:\n",
        Slot(slot="vignette"),
        "\n\nSearch when unsure.",
    )
    assert "Search when unsure." not in str(inserted.messages[0].content)
    bare = compile_request(
        generation_recipe(reg).model_copy(update={"prompt": placed}), reg.get
    )
    assert bare.messages[-1].content == ("Case:\n", Slot(slot="vignette"))

    clash = reg.add(
        Output(
            contract=ToolOutput(name="web_search", description="Answer."),
            json_schema={"type": "object"},
        )
    )
    with pytest.raises(StructuralError, match="web_search"):
        _ = compile_request(base.model_copy(update={"output": clash}), reg.get)

    assert texts(base, reg.get)["toolset"] == (
        "Search when unsure.",
        "Search the web.",
        "What to look up.",
    )
    twice = Toolset(tools=(web, web))
    _ = reg.add(twice)
    with pytest.raises(StructuralError, match="more than once"):
        reg.check([twice.digest])
    with pytest.raises(ValidationError, match="max_rounds"):
        _ = Skeleton.model_validate({**native.model_dump(), "max_rounds": None})
    with pytest.raises(ValidationError, match="auto"):
        _ = Skeleton.model_validate(
            {**plain.model_dump(), "body": {**plain.body, "tool_choice": "required"}}
        )


def test_tool_rounds_continue_the_request(reg: Registry) -> None:
    web = web_search(reg)
    tools = reg.add(Toolset(tools=(web,)))
    skeleton = compile_request(
        generation_recipe(reg).model_copy(update={"toolset": tools}), reg.get
    )
    body = skeleton.render(
        model="m", seed=1, fills={"vignette": "Chest pain.", "appendices": ""}
    )
    called: dict[str, JsonValue] = {
        "role": "assistant",
        "content": None,
        "reasoning": "Let me check.",
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": "web_search", "arguments": '{"query": "ACS"}'},
            }
        ],
    }
    response: dict[str, JsonValue] = {"choices": [{"message": called}]}
    assert tool_calls(response) == (
        ToolCall(id="c1", name="web_search", arguments='{"query": "ACS"}'),
    )
    assert tool_calls({"choices": [{"message": {"content": "ACS"}}]}) == ()
    follow_up = next_request(body, response, {"c1": "1. ACS - Wikipedia"})
    messages = follow_up["messages"]
    assert isinstance(messages, list) and isinstance(body["messages"], list)
    assert messages[: len(body["messages"])] == body["messages"]
    assert messages[len(body["messages"]) :] == [
        {"role": "assistant", "content": None, "tool_calls": called["tool_calls"]},
        {"role": "tool", "tool_call_id": "c1", "content": "1. ACS - Wikipedia"},
    ]
    assert {k: v for k, v in follow_up.items() if k != "messages"} == {
        k: v for k, v in body.items() if k != "messages"
    }
    with pytest.raises(StructuralError, match="c1"):
        _ = next_request(body, response, {})


def test_engine_argv_cannot_override_manifest(reg: Registry) -> None:
    engine = local_engine(reg)
    for argv in (
        ["--served-model-name=x"],
        ["--chat_template", "t.jinja"],
        ["--port=9000"],
        ["--host", "::"],
    ):
        with pytest.raises(ValidationError, match="may not set"):
            _ = LocalEngine.model_validate({**engine.model_dump(), "argv": argv})
    for argv in (["--config", "serve.yaml"], ["--config=serve.yaml"]):
        with pytest.raises(ValidationError, match="config"):
            _ = LocalEngine.model_validate({**engine.model_dump(), "argv": argv})
    for argv in (
        ["--served-model", "x"],
        ["--revis=r"],
        ["--served_model", "x"],
        ["--po", "9000"],
    ):
        with pytest.raises(ValidationError, match="may not abbreviate"):
            _ = LocalEngine.model_validate({**engine.model_dump(), "argv": argv})
    for argv in (
        ["google/gemma"],
        ["--max-model-len=8192", "google/gemma"],
        ["--enforce-eager", "--", "google/gemma"],
    ):
        with pytest.raises(ValidationError, match="bare arguments"):
            _ = LocalEngine.model_validate({**engine.model_dump(), "argv": argv})
    accepted = (
        "--max-model-len",
        "8192",
        "-tp",
        "2",
        "--seed",
        "-1",
        "--enforce-eager",
        "--default-chat-template-kwargs",
        '{"enable_thinking": false}',
    )
    _ = LocalEngine.model_validate({**engine.model_dump(), "argv": accepted})
    assert served_model_name(reg.add(engine), reg.get) == engine.digest


def test_bundle_roundtrip_and_tamper(reg: Registry) -> None:
    ids = world(reg)
    bundle = reg.bundle([ids["trial"], ids["canaries"], ids["scoring"]], generator=RIG)
    loaded, findings = Bundle.model_validate_json(bundle.model_dump_json()).load()
    assert findings == []
    assert ids["case"] in loaded
    digest, text = next(iter(bundle.components.items()))
    tampered = bundle.model_copy(
        update={"components": {**bundle.components, digest: text + " "}}
    )
    with pytest.raises(StructuralError, match="does not match"):
        _ = tampered.load()


def test_compilations_are_provenance(reg: Registry) -> None:
    recipe = generation_recipe(reg)
    skeleton = reg.add(compile_request(recipe, reg.get))
    compilation = Compilation(recipe=recipe, skeleton=skeleton, compiler=RIG)
    digest = reg.add(compilation)
    assert (
        reg.add(Compilation(recipe=recipe, skeleton=skeleton, compiler=RIG)) == digest
    )
    assert {"/recipe/prompt", "/skeleton"} <= {s.path for s in compilation.refs()}
    reg.check([digest])
    bundle = reg.bundle([digest], generator=RIG)
    assert {recipe.prompt, skeleton} <= bundle.components.keys()

    dangling = Compilation(
        recipe=recipe.model_copy(update={"prompt": "sha256:" + SHA}),
        skeleton=skeleton,
        compiler=RIG,
    )
    _ = reg.add(dangling)
    with pytest.raises(StructuralError, match="is missing"):
        reg.check([dangling.digest])


def test_a_scoring_pins_an_engine_serving_each_judge_s_weights(reg: Registry) -> None:
    ids = world(reg)
    scoring = resolve(reg.get, ids["scoring"], Scoring)
    assert scoring.cross_check(reg.get) == []
    assert scoring.engine_of(ids["judge"]) == ids["engine"]

    other = reg.add(remote_engine(reg, "openai/gpt-oss-20b"))
    elsewhere = JudgeEngine(judge=ids["judge"], engine=other)
    assert scoring.model_copy(update={"engines": (elsewhere,)}).cross_check(
        reg.get
    ) == [f"engine {other} serves other weights than judge {ids['judge']}'s"]
    unpinned = scoring.model_copy(update={"engines": ()})
    assert unpinned.cross_check(reg.get) == [
        "the scoring pins an engine for other judges than its scorer's"
    ]
    with pytest.raises(StructuralError, match="pins no engine for judge"):
        _ = unpinned.engine_of(ids["judge"])


def test_judges_fill_their_slots_from_a_view(reg: Registry) -> None:
    assert fill_text("text@1", ["Chest pain."]) == "Chest pain."
    assert fill_text("text@1", [["ACS", "PE"]]) == "ACS\nPE"
    assert fill_text("text@1", ["ACS", "PE"]) == "ACS\nPE"
    assert fill_text("text@1", []) == ""
    assert fill_text("text@1", [{"b": "å", "a": 1}]) == '{\n  "b": "å",\n  "a": 1\n}'
    assert fill_text("text@1", [1, "x"]) == '[\n  1,\n  "x"\n]'

    ids = world(reg)
    judge = resolve(reg.get, ids["judge"], Judge)
    assert "fill" not in json.loads(judge.canonical)
    view = View(output="/ddx", expectation="/ddx", metric="judge", judge=ids["judge"])
    fills = judge.fills(view, {"ddx": ["ACS", "PE"]}, {"ddx": ["ACS"]})
    assert fills == {"completion": "ACS\nPE", "expectation": "ACS"}
    skeleton = resolve(reg.get, judge.skeleton, Skeleton)
    body = skeleton.render(model="m", seed=None, fills=fills)
    assert body["messages"] == [{"role": "user", "content": "Grade: ACS\nPE"}]
    with pytest.raises(StructuralError, match="not this judge"):
        _ = judge.fills(View(metric="m"), {}, {})


def test_dangling_and_mistyped_refs(reg: Registry) -> None:
    ids = world(reg)
    bad = Trial(
        skeleton=ids["engine"], engine=ids["engine"], cases=(ids["case"],), seeds=(1,)
    )
    _ = reg.add(bad)
    with pytest.raises(StructuralError, match="is not one of"):
        reg.check([bad.digest])
    dangling = Judge(skeleton="sha256:" + SHA, model=ids["model"], seeds=(1,))
    _ = reg.add(dangling)
    with pytest.raises(StructuralError, match="is missing"):
        reg.check([dangling.digest])


def test_each_component_is_checked_on_its_own(reg: Registry) -> None:
    dangling = reg.add(
        Judge(skeleton="sha256:" + SHA, model="sha256:" + SHA, seeds=(1,))
    )
    other = reg.add(
        Appendix(
            vignette=Vignette(source="registry", id="c2", fingerprint=fp("v")),
            text="x",
        )
    )
    misbound = reg.add(
        Case(
            vignette=Vignette(source="registry", id="c1", fingerprint=fp("v")),
            appendices=(other,),
        )
    )
    with pytest.raises(StructuralError) as raised:
        reg.check([dangling, misbound])
    assert "is missing" in str(raised.value)
    assert "bound to another vignette" in str(raised.value)


def test_prepare_case(reg: Registry) -> None:
    raw = b"A 54-year-old\r\nwith chest pain.\n"
    vignette = Vignette(source="registry", id="c1", fingerprint=Fingerprint.of(raw))
    appendices = tuple(
        reg.add(Appendix(vignette=vignette, text=text))
        for text in ("Troponin 80 ng/L.", "ECG: ST elevation.")
    )
    case = Case(vignette=vignette, appendices=appendices)
    prepared = prepare_case(
        case, raw, reg.get, AppendixLayout(), ("newlines.lf@1", "strip@1")
    )
    assert prepared.fills == {
        "vignette": "A 54-year-old\nwith chest pain.",
        "appendices": "\n\nTroponin 80 ng/L.\n\nECG: ST elevation.",
    }
    assert (prepared.fingerprint, prepared.findings) == (vignette.fingerprint, ())

    edited = prepare_case(case, b"Edited at the source.", reg.get, AppendixLayout())
    assert edited.fingerprint == Fingerprint.of(b"Edited at the source.")
    assert [f.code for f in edited.findings] == ["case.drift"]

    keyed = Case(
        vignette=vignette.model_copy(
            update={"fingerprint": Fingerprint.of(raw, ("k1", b"secret"))}
        )
    )
    with pytest.raises(StructuralError, match="k1"):
        _ = prepare_case(keyed, raw, reg.get, AppendixLayout())
    assert not prepare_case(
        keyed, raw, reg.get, AppendixLayout(), key=("k1", b"secret")
    ).findings
    with pytest.raises(StructuralError, match="registry/c1 isn't UTF-8"):
        _ = prepare_case(case, b"\xff", reg.get, AppendixLayout())

    marked = b"\xef\xbb\xbf" + raw
    with_bom = prepare_case(
        case, marked, reg.get, AppendixLayout(), ("newlines.lf@1", "strip@1")
    )
    assert with_bom.fills["vignette"] == "A 54-year-old\nwith chest pain."
    assert with_bom.fingerprint == Fingerprint.of(marked)


def test_cleanup_ops_are_pinned() -> None:
    text = "\r\n  line one\r\n\r\n\r\nline two  \n"
    ops = ("newlines.lf@1", "blank_lines.collapse@1", "strip@1")
    assert clean(text, ops) == "line one\n\nline two"


def test_remote_engine_identity() -> None:
    a = RemoteModel(provider="example", name="gemma")
    assert a.digest != RemoteModel(provider="example", name="gemma-2").digest
    assert a.digest != RemoteModel(provider="other", name="gemma").digest
    reg = Registry()
    engine = reg.add(RemoteEngine(model=reg.add(a)))
    assert served_model_name(engine, reg.get) == "gemma"
    assert model_of(engine, reg.get) == model_of(a.digest, reg.get) == a
    with pytest.raises(StructuralError, match="not an engine"):
        _ = served_model_name(a.digest, reg.get)


def test_chat_template_check(reg: Registry) -> None:
    template = b"{{ bos_token }}{% for m in messages %}{{ m.content }}{% endfor %}"
    engine = local_engine(reg).model_copy(
        update={
            "chat_template": hashlib.sha256(template).hexdigest(),
        }
    )
    assert check_chat_template(engine, template) == []
    dated = template + b'{{ strftime_now("%d %b %Y") }}'
    assert [f.code for f in check_chat_template(engine, dated)] == [
        "engine.chat_template",
        "engine.chat_template_date",
    ]


def test_suggested_seeds_are_distinct_31_bit() -> None:
    seeds = suggest_seeds(8)
    assert len(set(seeds)) == 8
    assert all(0 <= s < 2**31 for s in seeds)


def test_lint(reg: Registry) -> None:
    ids = world(reg)
    codes = {f.code for f in lint(reg)}
    assert codes == {"model.revision", "engine.closure"}
    skeleton = reg.add(
        Skeleton(
            messages=(Message(role="user", content=(Slot(slot="vignette"),)),),
            body={"temperature": 0.005},
            contract=CompiledText(),
        )
    )
    trial = reg.add(
        Trial(skeleton=skeleton, engine=ids["engine"], cases=(ids["case"],), seeds=(1,))
    )
    assert [f.code for f in lint(reg, [trial])] == ["vllm.temperature_clamped"]


def test_expectations_are_linted_against_their_schema(reg: Registry) -> None:
    ids = world(reg)
    ddx = reg.add(
        ExpectationSchema(
            json_schema={
                "type": "object",
                "properties": {"ddx": {"type": "array", "items": {"type": "string"}}},
                "required": ["ddx"],
            }
        )
    )

    def findings(data: JsonValue, schema: str = ddx) -> list[tuple[str, str]]:
        expectation = reg.add(
            Expectation(case=ids["case"], expectation_schema=schema, data=data)
        )
        return [(f.code, f.message) for f in lint(reg, [expectation])]

    assert findings({"ddx": ["ACS"]}) == []
    assert findings({"ddx": ["ACS", 3]}) == [
        ("expectation.invalid", "at /ddx/1: 3 is not of type 'string'")
    ]
    assert findings({"ddx": [1, 2]}) == [
        ("expectation.invalid", "at /ddx/1: 2 is not of type 'string' (and 1 more)")
    ]
    assert findings([]) == [
        ("expectation.invalid", "at the root: [] is not of type 'object'")
    ]

    def schema_findings(json_schema: dict[str, JsonValue]) -> list[tuple[str, str]]:
        schema = reg.add(ExpectationSchema(json_schema=json_schema))
        return [(f.code, f.message) for f in lint(reg, [schema])]

    tuple_items: dict[str, JsonValue] = {"items": [{"type": "string"}]}
    assert schema_findings(tuple_items) == [
        (
            "expectation_schema.invalid",
            "at /items: [{'type': 'string'}] is not of type 'object', 'boolean'",
        )
    ]
    draft7 = "http://json-schema.org/draft-07/schema#"
    assert schema_findings({"$schema": draft7, **tuple_items}) == []
    assert schema_findings({"$schema": "https://example.org/draft"}) == [
        (
            "expectation_schema.invalid",
            "$schema 'https://example.org/draft' names no draft that can be checked",
        )
    ]

    broken = reg.add(ExpectationSchema(json_schema=tuple_items))
    assert findings(["anything"], broken) == []
    dangling = reg.add(
        ExpectationSchema(json_schema={"properties": {"ddx": {"$ref": "#/$defs/ddx"}}})
    )
    assert schema_findings({"properties": {"ddx": {"$ref": "#/$defs/ddx"}}}) == []
    assert findings({"ddx": []}, dangling) == [
        (
            "expectation.unchecked",
            "a $ref in the schema can't be resolved: /$defs/ddx",
        )
    ]
    assert findings({}, dangling) == []


def test_output_schemas_are_checked_against_their_draft(reg: Registry) -> None:
    def findings(json_schema: dict[str, JsonValue]) -> list[tuple[str, str]]:
        output = reg.add(Output(contract=NativeOutput(), json_schema=json_schema))
        return [(f.code, f.message) for f in lint(reg, [output])]

    assert findings({"type": "object"}) == []
    assert findings({"type": "array", "items": [{"type": "string"}]}) == [
        (
            "output.schema_invalid",
            "at /items: [{'type': 'string'}] is not of type 'object', 'boolean'",
        )
    ]
    assert findings({"$schema": "https://example.org/draft"}) == [
        (
            "output.schema_invalid",
            "$schema 'https://example.org/draft' names no draft that can be checked",
        )
    ]
    assert lint(reg, [reg.add(Output(contract=TextOutput()))]) == []


def test_a_text_contract_schema_its_guidance_doesnt_insert_is_found(
    reg: Registry,
) -> None:
    def codes(guidance: str | tuple[str | Insert, ...] | None) -> list[str]:
        output = Output(
            contract=TextOutput(), json_schema={"type": "object"}, guidance=guidance
        )
        return [f.code for f in lint(reg, [reg.add(output)])]

    assert codes(None) == ["output.schema_unshown"]
    assert codes("List the plausible diagnoses.") == ["output.schema_unshown"]
    assert codes(("Answer to: ", Insert(insert="schema"))) == []


def test_views_are_checked_against_the_expectation_schema(reg: Registry) -> None:
    closed = reg.add(
        ExpectationSchema(
            json_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {"ddx": {"type": "array"}},
            }
        )
    )
    scorer = reg.add(
        Scorer(
            entry_point="chatddx_scoring.match:score",
            version=1,
            expectation_schema=closed,
            views=(
                View(expectation="$.ddx[*]", metric="m"),
                View(expectation="$.targets", metric="m"),
            ),
        )
    )
    assert [(f.code, f.message) for f in lint(reg, [scorer])] == [
        (
            "view.unreachable",
            "view 1 picks '$.targets' from the expectation, but its schema has no "
            + "'$.targets'",
        )
    ]


def test_languages_are_linted_per_trial(reg: Registry) -> None:
    ids = world(reg)
    trial = resolve(reg.get, ids["trial"], Trial)

    def findings(languages: dict[str, str]) -> list[tuple[str, str, str]]:
        return [
            (f.code, f.level, f.message)
            for f in lint(reg, [ids["trial"]], languages=languages.get)
            if f.code.startswith("language.")
        ]

    case = trial.cases[0]
    assert findings({trial.skeleton: "sv", case: "sv"}) == []
    assert findings({trial.skeleton: "sv", case: "en"}) == [
        ("language.mixed", "warning", "the request is sv, but 1 of 1 cases is en")
    ]
    assert findings({case: "en"}) == [
        ("language.unknown", "info", "the request's language is unknown")
    ]
    assert findings({trial.skeleton: "sv"}) == [
        ("language.unknown", "info", "the language of 1 of 1 cases is unknown")
    ]
    assert [f.code for f in lint(reg, [ids["trial"]])] == []


def test_skeleton_and_engine_compatibility(reg: Registry) -> None:
    ids = world(reg)
    engine = local_engine(reg)

    def local(*argv: str) -> str:
        return reg.add(
            LocalEngine.model_validate({**engine.model_dump(), "argv": argv})
        )

    bare = local()
    parsers = local(
        "--enable-auto-tool-choice",
        "--tool_call_parser=hermes",
        "--reasoning-parser",
        "qwen3",
    )
    remote = reg.add(remote_engine(reg, "gemma"))
    user = Message(role="user", content=(Slot(slot="vignette"),))
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/A"}},
        "$defs": {"A": {"type": "string"}},
    }
    response_format: dict[str, JsonValue] = {
        "type": "json_schema",
        "json_schema": {"name": "output", "schema": schema},
    }

    def skeleton(contract: CompiledContract, **body: JsonValue) -> str:
        return reg.add(Skeleton(messages=(user,), body=body, contract=contract))

    native = skeleton(NativeOutput(), response_format=response_format)
    reasoning = skeleton(
        NativeOutput(),
        response_format=response_format,
        chat_template_kwargs={"enable_thinking": True},
    )
    silent = skeleton(
        NativeOutput(),
        response_format=response_format,
        chat_template_kwargs={"enable_thinking": False},
    )
    tool = skeleton(
        ToolOutput(name="f"),
        tools=[{"type": "function", "function": {"name": "f", "parameters": schema}}],
        tool_choice={"type": "function", "function": {"name": "f"}},
    )
    budget = skeleton(CompiledText(), thinking_token_budget=512)

    def findings(skeleton: str, engine: str) -> dict[str, str]:
        trial = reg.add(
            Trial(skeleton=skeleton, engine=engine, cases=(ids["case"],), seeds=(1,))
        )
        return {f.code: f.level for f in lint(reg, [trial])}

    assert findings(native, bare) == {"vllm.grammar_before_reasoning": "info"}
    assert findings(reasoning, bare) == {"vllm.grammar_before_reasoning": "warning"}
    assert findings(silent, bare) == {}
    assert findings(native, parsers) == {}
    assert findings(tool, bare) == {"vllm.tools_refused": "warning"}
    assert findings(tool, parsers) == {}
    with_tools = generation_recipe(reg).model_copy(
        update={"toolset": reg.add(Toolset(tools=(web_search(reg),)))}
    )
    native_tools = reg.add(compile_request(with_tools, reg.get))
    text = reg.add(Output(contract=TextOutput()))
    text_tools = reg.add(
        compile_request(with_tools.model_copy(update={"output": text}), reg.get)
    )
    assert findings(native_tools, parsers) == {
        "vllm.native_tools_uncallable": "warning"
    }
    assert findings(text_tools, bare) == {"vllm.tools_refused": "warning"}
    assert findings(text_tools, parsers) == {}
    assert findings(budget, bare) == {"vllm.thinking_budget_refused": "warning"}
    assert findings(budget, local("--reasoning-config", "{}")) == {}
    assert findings(native, remote) == {"schema.ref_unverified": "warning"}
    assert findings(tool, remote) == {"schema.ref_unverified": "warning"}
    assert findings(budget, remote) == {}

    def messages(skeleton: str, engine: str) -> list[str]:
        trial = reg.add(
            Trial(skeleton=skeleton, engine=engine, cases=(ids["case"],), seeds=(1,))
        )
        return [f.message for f in lint(reg, [trial])]

    ref = "the schema has $ref, which this engine isn't known to resolve; "
    assert messages(tool, remote) == [ref + "inline_refs@1 removes them"]
    referring = reg.add(
        Tool(
            name="lookup",
            description="Look a code up.",
            parameters=schema,
            entry_point="chatddx_tools.codes:lookup",
            version=1,
        )
    )
    with_refs = with_tools.model_copy(
        update={"toolset": reg.add(Toolset(tools=(web_search(reg), referring)))}
    )
    text_refs = reg.add(
        compile_request(with_refs.model_copy(update={"output": text}), reg.get)
    )
    assert messages(text_refs, remote) == [
        "the parameters of tool 'lookup' have $ref, which this engine isn't known "
        + "to resolve"
    ]
    assert messages(text_refs, parsers) == []

    judged = reg.add(
        Skeleton(
            purpose="judge",
            messages=(Message(role="user", content=(Slot(slot="completion"),)),),
            body={"response_format": response_format},
            contract=NativeOutput(),
        )
    )
    weights = model_of(remote, reg.get).digest
    judge = reg.add(Judge(skeleton=judged, model=weights, seeds=(1,)))
    assert [f.code for f in lint(reg, [judge])] == []
    paired = lint(reg, [judge], engines={judge: remote})
    assert [f.code for f in paired] == ["schema.ref_unverified"]


def test_vllm_034_is_linted_as_its_source_reads(reg: Registry) -> None:
    ids = world(reg)
    engine = local_engine(reg)

    def local(*argv: str, env: dict[str, str] | None = None) -> str:
        return reg.add(
            LocalEngine.model_validate(
                {
                    **engine.model_dump(),
                    "runtime": {**engine.runtime.model_dump(), "version": "0.34.0"},
                    "argv": argv,
                    "env": env or {},
                }
            )
        )

    tools = ("--enable-auto-tool-choice", "--tool-call-parser")
    gemma = local(*tools, "gemma4", "--reasoning-parser=gemma4")
    qwen = local(*tools, "qwen3_coder", "--reasoning-parser=qwen3")
    loose = local(*tools, "qwen3_coder", env={"VLLM_ENFORCE_STRICT_TOOL_CALLING": "0"})
    unread = local(*tools, "pythonic", "--reasoning-parser=qwen3")
    bare = local()
    reasoning_by_default = local(
        "--reasoning-parser=gemma4",
        "--default-chat-template-kwargs",
        '{"enable_thinking": true}',
    )
    user = Message(role="user", content=(Slot(slot="vignette"),))
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/A"}},
        "$defs": {"A": {"type": "string"}},
    }
    response_format: dict[str, JsonValue] = {
        "type": "json_schema",
        "json_schema": {"name": "output", "schema": schema},
    }

    def skeleton(contract: CompiledContract, **body: JsonValue) -> str:
        return reg.add(Skeleton(messages=(user,), body=body, contract=contract))

    native = skeleton(NativeOutput(), response_format=response_format)
    reasoning = skeleton(
        NativeOutput(),
        response_format=response_format,
        chat_template_kwargs={"enable_thinking": True},
    )
    effort = skeleton(
        NativeOutput(), response_format=response_format, reasoning_effort="high"
    )
    unshown = skeleton(
        NativeOutput(),
        response_format=response_format,
        reasoning_effort="high",
        include_reasoning=False,
    )
    tool = skeleton(
        ToolOutput(name="f"),
        tools=[{"type": "function", "function": {"name": "f", "parameters": schema}}],
        tool_choice={"type": "function", "function": {"name": "f"}},
    )
    budget = skeleton(CompiledText(), thinking_token_budget=512, temperature=0.001)
    with_tools = generation_recipe(reg).model_copy(
        update={"toolset": reg.add(Toolset(tools=(web_search(reg),)))}
    )
    native_tools = reg.add(compile_request(with_tools, reg.get))

    def findings(skeleton: str, engine: str) -> dict[str, str]:
        trial = reg.add(
            Trial(skeleton=skeleton, engine=engine, cases=(ids["case"],), seeds=(1,))
        )
        return {f.code: f.level for f in lint(reg, [trial])}

    assert findings(native, gemma) == {}
    assert findings(reasoning, gemma) == {"vllm.grammar_after_reasoning": "warning"}
    assert findings(effort, gemma) == {"vllm.grammar_after_reasoning": "warning"}
    assert findings(native, reasoning_by_default) == {
        "vllm.grammar_after_reasoning": "warning"
    }
    assert findings(reasoning, qwen) == {}
    assert findings(unshown, gemma) == {"vllm.grammar_before_reasoning": "warning"}
    assert findings(native, bare) == {"vllm.grammar_before_reasoning": "info"}
    assert findings(tool, gemma) == {"vllm.tool_unconstrained": "warning"}
    assert findings(tool, qwen) == {}
    assert findings(tool, unread) == {}
    assert findings(tool, bare) == {"vllm.tools_refused": "warning"}
    assert findings(native_tools, gemma) == {"vllm.native_tools_uncallable": "warning"}
    assert findings(native_tools, qwen) == {}
    assert findings(native_tools, loose) == {"vllm.native_tools_uncallable": "warning"}
    assert findings(native_tools, unread) == {}
    assert findings(budget, bare) == {
        "vllm.temperature_clamped": "warning",
        "vllm.thinking_budget_refused": "warning",
    }

    trial = reg.add(
        Trial(skeleton=tool, engine=gemma, cases=(ids["case"],), seeds=(1,))
    )
    assert [f.message for f in lint(reg, [trial])] == [
        "vLLM 0.34 doesn't constrain tool_choice 'f' with --tool-call-parser=gemma4, "
        + "so the tool may go uncalled"
    ]


def test_trials_keep_their_cases_sorted() -> None:
    a, b = "sha256:" + "a" * 64, "sha256:" + "b" * 64

    def trial(*cases: str) -> Trial:
        return Trial(
            skeleton="sha256:" + SHA, engine="sha256:" + SHA, cases=cases, seeds=(1,)
        )

    assert trial(b, a).cases == (a, b)
    assert trial(b, a).digest == trial(a, b).digest


def test_execution_schedule() -> None:
    cases = ["a", "b"]
    assert Execution().schedule(cases, 2) == [("a", 0), ("a", 1), ("b", 0), ("b", 1)]
    assert Execution(order="replicate_major@1").schedule(cases, 2) == [
        ("a", 0),
        ("b", 0),
        ("a", 1),
        ("b", 1),
    ]
    shuffled = Execution(order="shuffled@1", shuffle_seed=7)
    assert shuffled.schedule(cases, 2) == shuffled.schedule(cases, 2)
    assert sorted(shuffled.schedule(cases, 2)) == Execution().schedule(cases, 2)
    with pytest.raises(ValidationError, match="shuffle_seed"):
        _ = Execution(shuffle_seed=7)


def test_fingerprint_algorithms() -> None:
    plain = Fingerprint.of(b"vignette")
    assert (
        plain.alg == "sha256" and plain.hex == hashlib.sha256(b"vignette").hexdigest()
    )
    keyed = Fingerprint.of(b"vignette", ("k1", KEY))
    assert (
        keyed.alg == "hmac-sha256" and keyed.key_id == "k1" and keyed.hex != plain.hex
    )
    with pytest.raises(ValidationError, match="key_id"):
        _ = Fingerprint(key_id="k1", hex=plain.hex)


def test_intents_are_worked_out_from_the_facts_of_the_engine_s_model() -> None:
    reg = Registry()
    base = generation_recipe(reg)
    facts = ModelFacts(
        model="google/gemma-3-12b-it",
        reasoning=ReasoningFacts(
            default="on",
            off=Refusal(refused="always reasons", nearest="low"),
            on="medium",
            low=Writes(effort="low"),
            medium=Writes(effort="medium"),
            high=Refusal(refused="no high effort"),
            budget=Refusal(refused="no budget"),
        ),
        sampling=SamplingFacts(
            recommended={
                "low": SamplingValues(temperature=1.0),
                "medium": SamplingValues(temperature=0.8, top_p=0.9),
            }
        ),
    )
    recommended = reg.add(Sampling(recommended=True, max_output_tokens=512))
    off = base.model_copy(
        update={"reasoning": reg.add(Reasoning(level="off")), "sampling": recommended}
    )
    body = compile_request(off, reg.get, facts).body
    assert (body["reasoning_effort"], body["temperature"]) == ("low", 1.0)
    assert body["max_completion_tokens"] == 512
    landed, followed = landings(off, reg.get, facts)
    assert landed is not None and (landed.level, landed.nearest) == (
        "low",
        ("always reasons",),
    )
    assert followed == landed

    unasked = base.model_copy(update={"reasoning": None, "sampling": recommended})
    body = compile_request(unasked, reg.get, facts).body
    assert (body["temperature"], body["top_p"], "reasoning_effort" in body) == (
        0.8,
        0.9,
        False,
    )
    cooler = reg.add(Sampling(recommended=True, temperature=0.5))
    body = compile_request(
        unasked.model_copy(update={"sampling": cooler}), reg.get, facts
    ).body
    assert (body["temperature"], body["top_p"]) == (0.5, 0.9)

    refused: list[tuple[Level, int | None, str]] = [
        ("high", None, "no high effort"),
        ("low", 64, "no budget"),
    ]
    for level, budget, said in refused:
        asked = reg.add(Reasoning(level=level, thinking_token_budget=budget))
        with pytest.raises(StructuralError, match=f"gemma-3-12b-it: {said}"):
            _ = compile_request(
                base.model_copy(update={"reasoning": asked}), reg.get, facts
            )
    with pytest.raises(StructuralError, match="no facts about google/gemma-3-12b-it"):
        _ = compile_request(off, reg.get)
    other = facts.model_copy(update={"model": "other/model"})
    with pytest.raises(StructuralError, match="facts about other/model"):
        _ = compile_request(off, reg.get, other)
    with pytest.raises(ValidationError, match="worked out from the model's facts"):
        _ = Reasoning(level="off", effort="low")

    _ = reg.add(facts)
    skeleton, compilation = compiled(off, reg.get, RIG, facts)
    assert (compilation.facts, compilation.skeleton) == (facts.digest, skeleton.digest)
    assert compilation.cross_check(reg.get) == []
    assert compiled(off, reg.get, RIG, facts)[1].model_copy(
        update={"facts": reg.add(other)}
    ).cross_check(reg.get) == [
        "facts about other/model compiled a recipe for google/gemma-3-12b-it"
    ]


def test_a_recipe_is_fitted_to_what_the_facts_about_its_model_work_out() -> None:
    reg = Registry()
    base = generation_recipe(reg)
    facts = ModelFacts(
        model="google/gemma-3-12b-it",
        reasoning=ReasoningFacts(
            default="on",
            on="medium",
            low=Writes(effort="low"),
            medium=Writes(effort="medium"),
            high=Refusal(refused="no high effort"),
            budget=Refusal(refused="no budget"),
        ),
        sampling=SamplingFacts(recommended={"medium": SamplingValues(temperature=0.8)}),
    )
    recommended = reg.add(Sampling(recommended=True, temperature=0.5))
    unrecommended = Sampling(temperature=0.5)

    def fit(level: Level, budget: int | None = None) -> Recipe:
        asked = reg.add(Reasoning(level=level, thinking_token_budget=budget))
        return base.model_copy(update={"reasoning": asked, "sampling": recommended})

    assert fitted(fit("high", 64), reg.get, facts) == {
        "reasoning": Reasoning(level="default")
    }
    assert fitted(fit("medium"), reg.get, facts) == {}
    assert fitted(fit("low"), reg.get, facts) == {"sampling": unrecommended}
    assert fitted(fit("high", 64), reg.get, None) == {
        "reasoning": None,
        "sampling": unrecommended,
    }
    moving: list[tuple[Level, int | None, ModelFacts | None]] = [
        ("high", 64, facts),
        ("low", None, None),
    ]
    for level, budget, about in moving:
        recipe = fit(level, budget)
        found = fitted(recipe, reg.get, about)
        changes = {p: None if c is None else reg.add(c) for p, c in found.items()}
        moved = recipe.model_copy(update=changes)
        assert fitted(moved, reg.get, about) == {}
        _ = compile_request(moved, reg.get, about)


GEMMA = ModelFacts(
    model="google/gemma-3-12b-it",
    reasoning=ReasoningFacts(default="low", low=Writes(effort="low")),
    sampling=SamplingFacts(recommended={"low": SamplingValues(temperature=1.0)}),
)


def test_a_compilation_pins_the_facts_only_where_they_work_something_out() -> None:
    reg = Registry()
    _ = reg.add(GEMMA)
    literal = generation_recipe(reg)
    asked = literal.model_copy(update={"sampling": reg.add(Sampling(recommended=True))})

    assert compiled(literal, reg.get, RIG, GEMMA)[1].facts is None
    assert compiled(asked, reg.get, RIG, GEMMA)[1].facts == GEMMA.digest


def test_a_trial_or_judge_on_another_model_than_its_skeleton_s_is_linted() -> None:
    reg = Registry()
    ids = world(reg)
    _ = reg.add(GEMMA)
    asked = generation_recipe(reg).model_copy(
        update={"sampling": reg.add(Sampling(recommended=True))}
    )
    skeleton, compilation = compiled(asked, reg.get, RIG, GEMMA)
    _ = reg.add(skeleton)
    gpt_oss = reg.add(remote_engine(reg, "openai/gpt-oss-20b"))
    gemma = reg.add(remote_engine(reg, "google/gemma-3-12b-it"))
    judging = resolve(reg.get, ids["judge"], Judge).skeleton

    def found(engine: str, judged: bool = False) -> list[tuple[str, str]]:
        held = judging if judged else skeleton.digest
        weights = model_of(engine, reg.get).digest
        paired = (
            Judge(skeleton=held, model=weights, seeds=(1,))
            if judged
            else Trial(skeleton=held, engine=engine, cases=(ids["case"],), seeds=(1,))
        )
        return [
            (f.code, f.message)
            for f in lint(reg, [reg.add(paired)])
            if f.code in ("trial.engine_unmatched", "judge.model_unmatched")
        ]

    assert found(gpt_oss) == []
    _ = reg.add(compilation)
    assert found(gpt_oss) == [
        (
            "trial.engine_unmatched",
            "the skeleton is worked out for google/gemma-3-12b-it, but the engine "
            + "serves openai/gpt-oss-20b",
        )
    ]
    assert found(gemma) == found(ids["engine"]) == []
    for_judge = compilation.model_copy(update={"skeleton": judging})
    _ = reg.add(for_judge)
    assert found(gpt_oss, judged=True) == [
        (
            "judge.model_unmatched",
            "the skeleton is worked out for google/gemma-3-12b-it, but the judge's "
            + "model is openai/gpt-oss-20b",
        )
    ]
    _ = reg.add(compilation.model_copy(update={"facts": None}))
    assert found(gpt_oss) == []


def test_a_translation_follows_its_text_where_it_changed_in_place() -> None:
    before = {"prompt": ("Read it.", "Answer.", "Kept."), "output": ("Lines.",)}
    after = {"prompt": ("Read it.", "Answer briefly.", "Kept."), "output": ("Lines.",)}
    into = {
        "sv": {"Read it.": "Läs.", "Answer.": "Svara.", "Lines.": "Rader."},
        "de": {"Answer.": "Antworte.", "Elsewhere.": "Anderswo."},
    }
    assert remapped(before, after, into) == {
        "sv": {"Answer briefly.": "Svara.", "Lines.": "Rader.", "Read it.": "Läs."},
        "de": {"Answer briefly.": "Antworte.", "Elsewhere.": "Anderswo."},
    }
    added = {"prompt": ("Read it.", "First.", "Answer.", "Kept.")}
    assert remapped(before, added, into)["sv"]["Answer."] == "Svara."
    gone = {"prompt": ("Read it.",)}
    assert remapped(before, gone, into)["sv"] == into["sv"]

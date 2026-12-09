import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from jsonschema.validators import validator_for

from chatddx.factors.request import next_request
from chatddx.factors.response import tool_calls
from chatddx.fake_vllm.chat import (
    ANSWER,
    Call,
    Failure,
    Reply,
    accept,
    completion,
    instance,
    reasoned,
    stream,
)
from chatddx.fake_vllm.served import Refused, Served
from chatddx.fake_vllm.test.helpers import (
    QWEN_ARGV,
    SCHEMA,
    TOOLS,
    body,
    function,
    qwen,
    reply,
)
from chatddx.test.world import GPT_OSS_MODEL, QWEN_MODEL

GPT_OSS_ARGV = ("--reasoning-parser", "openai_gptoss", TOOLS[0], TOOLS[1], "openai")
HELD = {"type": "json_schema", "json_schema": {"schema": SCHEMA}}


def gpt_oss(*argv: str) -> Served:
    return Served.of(GPT_OSS_MODEL, argv or GPT_OSS_ARGV)


def refusal(served: Served, request: dict[str, Any]) -> Failure:
    with pytest.raises(Failure) as caught:
        _ = accept([served], request)
    return caught.value


def named(name: str) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name}}


def called(*names: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": "a cough"}]
    for n, name in enumerate(names):
        messages += [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call-{n}",
                        "type": "function",
                        "function": {"name": name, "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": f"call-{n}", "content": "done"},
        ]
    return messages


def valid(schema: Any, document: Any) -> bool:
    return not list(validator_for(schema)(schema).iter_errors(document))


def test_it_reads_vllm_serve_s_flags_as_vllm_does() -> None:
    served = Served.of(
        QWEN_MODEL,
        [
            "--served_model_name",
            "sha256:abc",
            "alias",
            "--max-model-len=4096",
            "--port",
            "1",
            "--port",
            "12100",
            "--config=ignored.yaml",
        ],
    )
    assert (served.names, served.name, served.max_model_len, served.port) == (
        ("sha256:abc", "alias"),
        "sha256:abc",
        4096,
        12100,
    )
    assert (Served.of(QWEN_MODEL).names, Served.of(QWEN_MODEL).max_model_len) == (
        (QWEN_MODEL,),
        32768,
    )
    assert Served.of(GPT_OSS_MODEL).max_model_len == 131072
    assert not Served.of(QWEN_MODEL, ["--tool-call-parser", "hermes"]).parses_tools
    assert qwen().parses_tools


def test_it_won_t_start_where_vllm_won_t_or_where_it_can_t_follow() -> None:
    with pytest.raises(Refused, match="invalid tool call parser"):
        _ = Served.of(QWEN_MODEL, ["--enable-auto-tool-choice"])
    with pytest.raises(Refused, match="--config FILE"):
        _ = Served.of(QWEN_MODEL, ["--config", "serve.yaml"])
    with pytest.raises(Refused, match="as an integer"):
        _ = Served.of(QWEN_MODEL, ["--max-model-len", "32k"])
    with pytest.raises(Refused, match="no JSON object"):
        _ = Served.of(QWEN_MODEL, ["--default-chat-template-kwargs", "[]"])


def test_its_fingerprint_follows_its_setup_and_mode() -> None:
    fingerprint = Served.of(QWEN_MODEL).system_fingerprint
    assert fingerprint is not None and fingerprint.startswith("vllm-0.24.0+fake-")
    assert Served.of(QWEN_MODEL, ["--port", "1"]).system_fingerprint != fingerprint
    assert (
        Served.of(QWEN_MODEL, ["--fingerprint-mode", "none"]).system_fingerprint is None
    )
    custom = ["--fingerprint-mode", "custom", "--fingerprint-value", "mine"]
    assert Served.of(QWEN_MODEL, custom).system_fingerprint == "mine"


def test_it_answers_as_the_model_it_serves_or_not_at_all() -> None:
    served = Served.of(QWEN_MODEL, ["--served-model-name", "sha256:abc"])
    response = completion(served, body("sha256:abc"), reply(served, body("sha256:abc")))
    assert response["model"] == "sha256:abc"
    assert accept([served], body("")) == served
    missing = refusal(served, body(QWEN_MODEL))
    assert (missing.status, missing.type, missing.param) == (
        404,
        "NotFoundError",
        "model",
    )
    assert (
        missing.body()["error"]["message"]
        == f"The model `{QWEN_MODEL}` does not exist."
    )


def test_qwen3_thinks_unless_told_not_to() -> None:
    assert reply(qwen(), body()).reasoning == reasoned(body())
    off = body(chat_template_kwargs={"enable_thinking": False})
    assert reply(qwen(), off).reasoning is None
    assert reply(qwen(), body(reasoning_effort="none")).reasoning is None
    assert reply(qwen(), body(reasoning_effort="low")).reasoning is not None
    on = body(reasoning_effort="none", chat_template_kwargs={"enable_thinking": True})
    assert reply(qwen(), on).reasoning is not None


def test_the_server_s_template_kwargs_are_the_default_a_request_overrides() -> None:
    quiet = qwen(
        *QWEN_ARGV, "--default-chat-template-kwargs", '{"enable_thinking": false}'
    )
    assert reply(quiet, body()).reasoning is None
    assert reply(quiet, body(reasoning_effort="low")).reasoning is not None
    on = body(chat_template_kwargs={"enable_thinking": True})
    assert reply(quiet, on).reasoning is not None


def test_gpt_oss_always_reasons_and_harmony_takes_three_efforts() -> None:
    off = body(GPT_OSS_MODEL, chat_template_kwargs={"enable_thinking": False})
    assert reply(gpt_oss(), off).reasoning is not None
    for effort in ("low", "medium", "high"):
        assert reply(gpt_oss(), body(GPT_OSS_MODEL, reasoning_effort=effort)).reasoning
    none = refusal(gpt_oss(), body(GPT_OSS_MODEL, reasoning_effort="none"))
    assert none.message == "Harmony does not support reasoning_effort='none'"
    minimal = refusal(gpt_oss(), body(GPT_OSS_MODEL, reasoning_effort="minimal"))
    assert minimal.message == (
        "reasoning_effort='minimal' is not supported by Harmony. Supported values "
        + "are: high, medium, low."
    )


def test_a_model_of_no_family_it_knows_doesn_t_reason() -> None:
    llama = "meta-llama/Llama-3.1-8B"
    assert reply(Served.of(llama), body(llama)).reasoning is None


def test_it_thinks_about_the_fields_it_was_sent() -> None:
    thought = reasoned(
        body(
            GPT_OSS_MODEL, reasoning_effort="low", temperature=1.0, response_format=HELD
        )
    )
    assert (
        'reasoning_effort="low" temperature=1.0 response_format=json_schema' in thought
    )
    assert "user (2 words)" in thought


def test_a_reasoning_budget_cuts_the_reasoning_short_where_reasoning_is_set_up() -> (
    None
):
    cut = reply(qwen(), body(thinking_token_budget=3, temperature=0))
    assert (cut.reasoning, cut.content, cut.finish) == ("I am the ", ANSWER, "stop")
    configured = Served.of(
        QWEN_MODEL, ["--reasoning-config", '{"think_end_str": "</think>"}']
    )
    assert reply(configured, body(thinking_token_budget=3, temperature=0)).content
    refused = refusal(Served.of(QWEN_MODEL), body(thinking_token_budget=3))
    assert refused.message.startswith(
        "thinking_token_budget is set but reasoning_config is not configured."
    )
    assert refused.status == 400


def test_max_tokens_are_spent_on_reasoning_first() -> None:
    cut = reply(qwen(), body(max_completion_tokens=5))
    assert (cut.reasoning, cut.content, cut.finish) == (
        "I am the fake vLLM, ",
        "",
        "length",
    )
    assert reply(qwen(), body(max_tokens=5)) == cut


def test_without_a_reasoning_parser_the_reasoning_stays_in_the_content() -> None:
    qwen_reply = reply(Served.of(QWEN_MODEL), body(temperature=0))
    assert qwen_reply.reasoning is None
    assert (
        qwen_reply.content
        == f"<think>\n{reasoned(body(temperature=0))}\n</think>\n\n{ANSWER}"
    )
    harmony = body(GPT_OSS_MODEL, temperature=0)
    harmony_reply = reply(Served.of(GPT_OSS_MODEL), harmony)
    assert harmony_reply.reasoning is None
    assert harmony_reply.content == f"analysis{reasoned(harmony)}assistantfinal{ANSWER}"


def test_without_a_reasoning_parser_a_grammar_leaves_no_room_to_reason() -> None:
    no_reasoner = qwen(TOOLS[0], TOOLS[1], "hermes")
    held = reply(no_reasoner, body(response_format=HELD))
    assert (held.reasoning, json.loads(held.content)) == (None, {"ok": False})
    tool = body(
        tools=[function("final_result", SCHEMA)], tool_choice=named("final_result")
    )
    by_tool = reply(no_reasoner, tool)
    assert (by_tool.reasoning, by_tool.content) == (None, "")
    assert reply(qwen(), tool).reasoning is not None
    free = reply(no_reasoner, body(temperature=0))
    assert free.content.startswith("<think>\n")


def test_it_leaves_the_reasoning_out_when_asked_to() -> None:
    assert reply(qwen(), body(include_reasoning=False)).reasoning is None


def test_only_an_exact_zero_temperature_is_greedy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def answer(**fields: Any) -> str:
        return reply(qwen(), body(**fields)).content

    assert answer(temperature=0, seed=1) == answer(temperature=0, seed=2) == ANSWER
    with caplog.at_level(logging.WARNING):
        tiny = {answer(temperature=0.001, seed=seed) for seed in range(3)}
    assert len(tiny) == 3
    assert "temperature 0.001 is less than 0.01" in caplog.text
    assert "maxed it out to 0.01" in caplog.text
    assert answer(temperature=0.7, seed=5) == answer(temperature=0.7, seed=5)


def test_what_it_writes_follows_references_unions_and_counts() -> None:
    schema = {
        "$defs": {
            "Diagnosis": {"type": "object", "properties": {"name": {"type": "string"}}}
        },
        "type": "object",
        "properties": {
            "diagnoses": {
                "type": "array",
                "items": {"$ref": "#/$defs/Diagnosis"},
                "minItems": 2,
                "maxItems": 2,
            },
            "severity": {"enum": ["high", "low"]},
            "kind": {"const": "plan"},
            "maybe": {"anyOf": [{"type": "null"}, {"type": "integer"}]},
        },
    }
    assert instance(schema) == {
        "diagnoses": [{"name": "fake name 1"}, {"name": "fake name 2"}],
        "severity": "high",
        "kind": "plan",
        "maybe": 1,
    }


def test_held_or_shown_a_schema_it_answers_with_a_document_that_holds() -> None:
    assert json.loads(reply(qwen(), body(response_format=HELD)).content) == {
        "ok": False
    }
    shown = {"role": "system", "content": f"Answer with this:\n{json.dumps(SCHEMA)}"}
    messages = [shown, {"role": "user", "content": "a cough"}]
    assert json.loads(reply(qwen(), body(messages=messages)).content) == {"ok": False}
    json_object = body(response_format={"type": "json_object"})
    assert json.loads(reply(qwen(), json_object).content) == {}


def test_a_named_tool_is_called_and_stops() -> None:
    tool = body(
        tools=[function("final_result", SCHEMA)], tool_choice=named("final_result")
    )
    called_once = reply(qwen(), tool)
    assert called_once.calls == (
        Call("final_result", '{"ok": false}', "chatcmpl-tool-fake-0"),
    )
    assert (called_once.content, called_once.finish) == ("", "stop")


def test_required_calls_the_toolset_then_the_answer_tool_offered_last() -> None:
    tools = [function("lookup"), function("now"), function("final_result", SCHEMA)]
    choose: dict[str, Any] = {"tools": tools, "tool_choice": "required"}

    def call(*before: str) -> Call:
        [made] = reply(qwen(), body(messages=called(*before), **choose)).calls
        return made

    assert call().name == "lookup"
    assert call("lookup").name == "now"
    assert call("lookup", "now") == Call(
        "final_result", '{"ok": false}', "chatcmpl-tool-fake-2"
    )
    assert reply(qwen(), body(**choose)).finish == "tool_calls"


def test_auto_calls_each_tool_once_then_answers() -> None:
    tools = [function("lookup"), function("now")]
    assert [c.name for c in reply(qwen(), body(tools=tools)).calls] == ["lookup"]
    assert reply(qwen(), body(tools=tools)).finish == "tool_calls"
    done = reply(
        qwen(), body(tools=tools, messages=called("lookup", "now"), temperature=0)
    )
    assert (done.calls, done.content, done.finish) == ((), ANSWER, "stop")


def test_auto_with_a_response_format_answers_by_the_schema_and_calls_nothing() -> None:
    held = reply(qwen(), body(tools=[function("lookup")], response_format=HELD))
    assert (held.calls, json.loads(held.content)) == ((), {"ok": False})


def test_without_a_tool_parser_tools_are_refused() -> None:
    tools = [function("final_result", SCHEMA)]
    for served in (
        Served.of(QWEN_MODEL),
        Served.of(QWEN_MODEL, ["--tool-call-parser", "hermes"]),
    ):
        auto = refusal(served, body(tools=tools))
        assert auto.message == (
            '"auto" tool choice requires --enable-auto-tool-choice and '
            + "--tool-call-parser to be set"
        )
        required = refusal(served, body(tools=tools, tool_choice="required"))
        assert required.message == (
            'tool_choice="required" requires --tool-call-parser to be set'
        )
        by_name = refusal(served, body(tools=tools, tool_choice=named("final_result")))
        assert by_name.message.endswith("requires --tool-call-parser to be set")
    assert (
        reply(Served.of(QWEN_MODEL), body(tools=tools, tool_choice="none")).calls == ()
    )


def test_without_a_tool_parser_harmony_goes_out_unconstrained() -> None:
    harmony = Served.of(GPT_OSS_MODEL, ["--reasoning-parser", "openai_gptoss"])
    tool = body(
        GPT_OSS_MODEL,
        tools=[function("final_result", SCHEMA)],
        tool_choice=named("final_result"),
        temperature=0,
    )
    loose = reply(harmony, tool)
    assert (loose.calls, loose.content, loose.reasoning is not None) == (
        (),
        ANSWER,
        True,
    )


def test_a_tool_choice_must_name_a_tool_it_is_offered() -> None:
    assert refusal(qwen(), body(tool_choice="required")).param == "tool_choice"
    stray = refusal(
        qwen(), body(tools=[function("lookup")], tool_choice=named("other"))
    )
    assert stray.message.startswith(
        "The tool specified in `tool_choice` does not match"
    )
    assert refusal(qwen(), body(tools=[])).message.startswith("`tools` must not be")
    assert refusal(qwen(), body(tools=[function("x")], tool_choice="any")).param == (
        "tool_choice"
    )


def test_it_returns_token_ids_only_when_asked() -> None:
    plain = completion(qwen(), body(), reply(qwen(), body()))
    assert plain["prompt_token_ids"] is None
    assert plain["choices"][0]["token_ids"] is None
    asked = body(return_token_ids=True)
    response = completion(qwen(), asked, reply(qwen(), asked))
    usage = response["usage"]
    assert len(response["prompt_token_ids"]) == usage["prompt_tokens"] == 2
    assert len(response["choices"][0]["token_ids"]) == usage["completion_tokens"]
    other = body(
        messages=[{"role": "user", "content": "a fever"}], return_token_ids=True
    )
    assert (
        completion(qwen(), other, reply(qwen(), other))["prompt_token_ids"]
        != (response["prompt_token_ids"])
    )
    assert response["system_fingerprint"] == qwen().system_fingerprint


def test_it_answers_whole_when_asked_not_to_stream() -> None:
    harmony = body(GPT_OSS_MODEL, temperature=0)
    message = completion(gpt_oss(), harmony, reply(gpt_oss(), harmony))["choices"][0][
        "message"
    ]
    assert (message["content"], message["reasoning"]) == (ANSWER, reasoned(harmony))
    assert "tool_calls" not in message


def events(chunks: Iterator[tuple[str, int]]) -> list[Any]:
    lines = [chunk.removeprefix("data: ").strip() for chunk, _ in chunks]
    assert lines[-1] == "[DONE]"
    return [json.loads(line) for line in lines[:-1]]


def streamed(
    served: Served, request: dict[str, Any], runaway: bool = False
) -> list[Any]:
    return events(stream(served, request, reply(served, request, runaway)))


def deltas(chunks: list[Any]) -> list[dict[str, Any]]:
    return [c["choices"][0]["delta"] for c in chunks if c["choices"]]


def test_it_streams_the_reasoning_then_the_answer_then_the_usage() -> None:
    request = body(stream_options={"include_usage": True}, temperature=0)
    chunks = streamed(qwen(), request)
    assert deltas(chunks)[0] == {"role": "assistant", "content": ""}
    assert "".join(d.get("reasoning", "") for d in deltas(chunks)) == reasoned(request)
    assert "".join(d.get("content", "") for d in deltas(chunks)) == ANSWER
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["usage"]["prompt_tokens"] == 2
    assert chunks[-1]["system_fingerprint"] == qwen().system_fingerprint
    assert "system_fingerprint" not in chunks[-2]
    assert "system_fingerprint" in streamed(qwen(), body())[-1]


def test_it_streams_the_prompt_s_token_ids_in_its_first_chunk_only() -> None:
    chunks = streamed(qwen(), body(return_token_ids=True))
    assert [("prompt_token_ids" in c) for c in chunks].count(True) == 1
    assert len(chunks[0]["prompt_token_ids"]) == 2
    assert all("token_ids" in c["choices"][0] for c in chunks[1:-1])
    assert "prompt_token_ids" not in streamed(qwen(), body())[0]


def test_it_streams_a_call_as_its_name_then_its_arguments() -> None:
    tool = body(
        tools=[function("final_result", SCHEMA)], tool_choice=named("final_result")
    )
    chunks = streamed(qwen(), tool)
    calls = [call for d in deltas(chunks) for call in d.get("tool_calls", [])]
    assert calls[0]["function"] == {"name": "final_result", "arguments": ""}
    assert "".join(c["function"]["arguments"] for c in calls) == '{"ok": false}'
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    required = streamed(qwen(), tool | {"tool_choice": "required"})
    assert required[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_it_streams_calls_made_at_once_one_after_another_by_their_index() -> None:
    made = Reply(
        None,
        "",
        (Call("lookup", '{"q": "a"}', "call-a"), Call("now", "{}", "call-b")),
        "tool_calls",
    )
    calls = [
        call
        for d in deltas(events(stream(qwen(), body(), made)))
        for call in d.get("tool_calls", [])
    ]
    started = [c for c in calls if "id" in c]
    assert [(c["index"], c["id"], c["function"]["name"]) for c in started] == [
        (0, "call-a", "lookup"),
        (1, "call-b", "now"),
    ]


def test_asked_for_it_it_counts_the_usage_on_every_chunk_as_it_goes() -> None:
    options = {"include_usage": True, "continuous_usage_stats": True}
    chunks = streamed(qwen(), body(stream_options=options))
    counts = [chunk["usage"]["completion_tokens"] for chunk in chunks]
    assert counts[0] == 0
    assert counts == sorted(counts)
    assert counts[-2] == counts[-1] > 0
    assert {chunk["usage"]["prompt_tokens"] for chunk in chunks} == {2}
    alone = streamed(qwen(), body(stream_options={"continuous_usage_stats": True}))
    assert not any("usage" in chunk for chunk in alone)


def test_running_away_it_answers_then_writes_newlines_till_max_tokens_run_out() -> None:
    limited = body(
        max_tokens=100, stream_options={"include_usage": True}, temperature=0
    )
    chunks = streamed(qwen(), limited, runaway=True)
    newlines = sum(d.get("content") == "\n" for d in deltas(chunks))
    assert newlines > 0
    assert (
        "".join(d.get("content", "") for d in deltas(chunks))
        == ANSWER + "\n" * newlines
    )
    assert chunks[-2]["choices"][0]["finish_reason"] == "length"
    assert chunks[-1]["usage"]["completion_tokens"] == 100


def test_running_away_with_no_max_tokens_it_writes_till_the_context_runs_out() -> None:
    small = Served.of(QWEN_MODEL, [*QWEN_ARGV, "--max-model-len", "500"])
    usage = completion(small, body(), reply(small, body(), runaway=True))["usage"]
    assert usage["total_tokens"] == 500


def test_a_call_or_an_answer_cut_short_doesn_t_run_away() -> None:
    call = reply(qwen(), body(tools=[function("lookup")]), runaway=True)
    cut = reply(qwen(), body(max_tokens=5), runaway=True)
    assert (call.runaway, call.finish) == (0, "tool_calls")
    assert (cut.runaway, cut.finish) == (0, "length")


def test_held_to_a_schema_it_runs_away_before_the_closing_brace() -> None:
    held = reply(qwen(), body(response_format=HELD), runaway=True)
    assert held.content == json.dumps({"ok": False}, indent=2).removesuffix("}")
    assert held.runaway > 0


def test_a_tool_round_goes_from_the_toolset_to_the_answer_tool() -> None:
    first = body(
        tools=[function("lookup", SCHEMA), function("final_result", SCHEMA)],
        tool_choice="required",
    )
    response = completion(qwen(), first, reply(qwen(), first))
    [lookup] = tool_calls(response)
    second = next_request(first, response, {lookup.id: "nothing found"})
    [answer] = tool_calls(completion(qwen(), second, reply(qwen(), second)))
    assert (lookup.name, answer.name) == ("lookup", "final_result")
    assert lookup.id != answer.id


GEMMA_MODEL = "google/medgemma-2-E4B-it"
GEMMA_ARGV = ("--reasoning-parser", "gemma4", *TOOLS[:1], TOOLS[1], "gemma4")


def gemma(*argv: str) -> Served:
    return Served.of(GEMMA_MODEL, argv or GEMMA_ARGV, "0.34")


def test_it_answers_as_vllm_0_34_or_0_24_only() -> None:
    assert gemma().version == "0.34.0+fake"
    with pytest.raises(Refused, match="not 0.32"):
        _ = Served.of(QWEN_MODEL, QWEN_ARGV, "0.32.1")


def test_on_0_34_its_refusals_read_as_0_34_s() -> None:
    assert refusal(gemma(), body("other")).message == (
        f"The model `other` does not exist. Valid aliases: {GEMMA_MODEL}."
    )
    stray = refusal(
        gemma(), body(GEMMA_MODEL, tools=[function("x")], tool_choice=named("y"))
    )
    assert stray.message == (
        "The tool `y` specified in `tool_choice` does not match any of the "
        + "specified `tools`"
    )
    unparsed = refusal(
        Served.of(GEMMA_MODEL, (), "0.34"),
        body(GEMMA_MODEL, tools=[function("x")], tool_choice=named("x")),
    )
    assert unparsed.message == (
        'tool_choice=function "x" requires --tool-call-parser to be set'
    )


def test_on_0_34_no_tools_are_taken_as_none() -> None:
    for choice in ("auto", "required"):
        empty = reply(gemma(), body(GEMMA_MODEL, tools=[], tool_choice=choice))
        assert empty.calls == ()
    assert refusal(
        gemma(), body(GEMMA_MODEL, tools=[], tool_choice=named("x"))
    ).message.startswith("The tool `x` specified")


def test_on_0_34_gemma4_holds_no_tool_choice_to_a_call() -> None:
    tools = [function("final_result", SCHEMA)]
    off = {"chat_template_kwargs": {"enable_thinking": False}, "temperature": 0}
    for choice in (named("final_result"), "required"):
        loose = reply(
            gemma(), body(GEMMA_MODEL, tools=tools, tool_choice=choice, **off)
        )
        assert (loose.calls, loose.content, loose.finish) == ((), ANSWER, "stop")


def test_on_0_34_gemma4_reasoning_under_a_schema_answers_unconstrained() -> None:
    reasoning_on = body(
        GEMMA_MODEL,
        response_format=HELD,
        chat_template_kwargs={"enable_thinking": True},
        temperature=0,
    )
    unheld = reply(gemma(), reasoning_on)
    assert (unheld.reasoning, unheld.content) == (None, ANSWER)
    held = reply(gemma(), body(GEMMA_MODEL, response_format=HELD))
    assert (held.reasoning, json.loads(held.content)) == (None, {"ok": False})


def test_on_0_34_a_tagged_parser_calls_beside_a_response_format() -> None:
    qwen_034 = Served.of(QWEN_MODEL, QWEN_ARGV, "0.34")
    tools = [function("lookup")]
    first = reply(qwen_034, body(tools=tools, response_format=HELD))
    assert [c.name for c in first.calls] == ["lookup"]
    then = reply(
        qwen_034, body(tools=tools, response_format=HELD, messages=called("lookup"))
    )
    assert (then.calls, json.loads(then.content)) == ((), {"ok": False})


def test_on_0_34_without_reasoning_a_grammar_holds_from_the_first_token() -> None:
    qwen_034 = Served.of(QWEN_MODEL, QWEN_ARGV, "0.34")
    asked = body(response_format=HELD, include_reasoning=False, return_token_ids=True)
    held = reply(qwen_034, asked)
    assert (held.reasoning, json.loads(held.content)) == (None, {"ok": False})
    response = completion(qwen_034, asked, held)
    assert response["choices"][0]["token_ids"] is None
    assert response["prompt_token_ids"]
    harmony = Served.of(GPT_OSS_MODEL, GPT_OSS_ARGV, "0.34")
    assert reply(harmony, body(GPT_OSS_MODEL, response_format=HELD)).reasoning

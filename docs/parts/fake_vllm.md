# The fake vLLM

`chatddx.fake_vllm` stands in for vLLM 0.24 or 0.34 where no real one runs: the tests, the Worlds' fake engines and
stand-ins (`chatddx fake-engines`) and the scripted runs. It serves vLLM's chat completions, streamed or not, and its
`/v1/models`, `/health` and `/version` (`src/chatddx/fake_vllm/server.py:server`), set up by `vllm serve`'s own flags
(`src/chatddx/fake_vllm/served.py:Served.of`), and refuses what vLLM refuses, with vLLM's errors
(`src/chatddx/fake_vllm/chat.py:check`). It answers with made-up diagnoses or an instance of the schema or tool it is
held to (`src/chatddx/fake_vllm/chat.py:respond`), or with the next turn of a :Script
(`src/chatddx/fake_vllm/chat.py:scripted`). It follows vLLM as docs/vllm.md pins it, topic by topic; what follows is
how.

It is sent sensitive content as an engine is, and keeps and logs none of it.

## How it's built

`chatddx fake-vllm [--release R] [--delay S] [--runaway] [--script PATH] MODEL [vllm serve's flags]` reads
`vllm serve`'s own flags, so it can stand in for vLLM on the same command line. A request goes `server.py` →
`chat.py:accept`, which refuses it or picks the served model → `chat.py:respond`, which decides a `Reply` →
`chat.py:completion` or `chat.py:stream`, which shape it. `served.py:Served` is the server's set-up, read once from the
command line. Paths are relative to `src/chatddx/fake_vllm/`.

Tested in `test/test_fake_engines.py`.

`chatddx fake-engines [--world DIR] [--delay S] [--runaway] [ENDPOINT …]` serves the endpoints named, or every endpoint
of the World, each on a server of its own where its start-up says, till Ctrl-C, with `fake-vllm`'s `--delay` and
`--runaway`. It refuses an endpoint whose engine's runtime closure isn't `chatddx fake-vllm`. A remote engine's endpoint
on this machine gets a stand-in: the engine's model, served under its own name at the endpoint's address, parsing tool
calls as a hosted API does, and asking for the key in the variable the endpoint's credential names, which must be set.
The engines come from the store, where sync-archive put them.

Each entry is one emulated behaviour, then a line with:

- what it follows: a topic of docs/vllm.md, as the release the fake answers as has it, under "Both releases" and under
  that release; `vLLM, unpinned` where it copies vLLM without a topic to pin it yet; or `fake` where vLLM has no
  counterpart and the behaviour is the fake's own;
- where it is coded;
- the tests that pin it (`src/chatddx/fake_vllm/test/`), or `untested`.

The sections follow the sections of `test/test_fake_vllm.py`; "HTTP" is `test/test_fake_vllm_server.py`. Two tests cut
across them: `src/chatddx/test/test_worlds.py:test_each_fake_answers_each_skeleton_or_refuses_it_as_vllm_would` renders
every skeleton of every World for each of its fake endpoints, and checks each answer against its contract and schema, or
the fake's refusal against the `vllm.*` lints; `test_a_tool_round_goes_from_the_toolset_to_the_answer_tool` runs a tool
round through `next_request`.

## Serving

- **Release.** `--release` `0.24` (the default) or `0.34`, docs/vllm.md's releases; any other won't start. An entry
  below says where the two differ. A fake engine answers as its runtime's version. fake · `served.py:release_of`,
  `Served.release`, `src/chatddx/scripted/fakes.py:_version` · `test_it_answers_as_vllm_0_34_or_0_24_only`,
  `test_it_says_the_release_it_answers_as`
- **Flag spelling.** `_` reads as `-` up to the first `.`, `--flag=value` works, the last of a repeated flag wins, and a
  flag's values run to the next `--` argument. Bare arguments are skipped. docs/vllm.md, "Flag spelling and config
  files" · `served.py:_options` · `test_it_reads_vllm_serve_s_flags_as_vllm_does`
- **`--config`.** `--config=FILE` is ignored. `--config FILE` refuses to start, since the fake can't read YAML.
  docs/vllm.md, "Flag spelling and config files" · `served.py:_options` ·
  `test_it_reads_vllm_serve_s_flags_as_vllm_does`, `test_it_won_t_start_where_vllm_won_t_or_where_it_can_t_follow`
- **Flag values.** A flag read for one value refuses to start with none or several; `--max-model-len` and `--port`
  refuse a non-integer. fake · `served.py:_one`, `served.py:_int` ·
  `test_it_won_t_start_where_vllm_won_t_or_where_it_can_t_follow`
- **API keys.** `--api-key` takes one key or more; then every `/v1` request needs one of them as a bearer token, and is
  otherwise answered 401 with `{"error": "Unauthorized"}`. `/health` and `/version` answer anyone. vLLM, unpinned ·
  `served.py:Served.of`, `server.py:_Handler._authorized` ·
  `test_with_an_api_key_it_asks_for_a_key_as_a_bearer_on_v1_only`, `test_an_api_key_takes_a_key`
- **Served names.** `--served-model-name` takes one or more names, else the model is its own name. The first name is the
  one responses carry. docs/vllm.md, "Errors" and "Models listed" · `served.py:Served.of`, `Served.name` ·
  `test_it_reads_vllm_serve_s_flags_as_vllm_does`, `test_it_answers_as_the_model_it_serves_or_not_at_all`
- **Context.** `--max-model-len`, else the model's own from `CONTEXT`, else `DEFAULT_CONTEXT`. fake (vLLM reads it from
  the model's config) · `served.py:CONTEXT`, `Served.of` · `test_it_reads_vllm_serve_s_flags_as_vllm_does`
- **Reasoning set-up.** `--reasoning-parser` and `--reasoning-config` count by being there; their values aren't read.
  docs/vllm.md, "When the grammar starts" and "Reasoning budget" · `Served.reasoning_parser`, `Served.reasoning_config`
  · see "Reasoning"
- **Tool set-up.** `--enable-auto-tool-choice` and `--tool-call-parser`. Tools are parsed only with both; the first
  without the second won't start. The parser's name is read only on 0.34: `hermes` and `qwen3_coder` as having a
  structural tag, `gemma4` as constraining no call. docs/vllm.md, "Tools without a tool parser" and "Auto tool choice
  without a parser" · `Served.of`, `Served.parses_tools` · `test_it_reads_vllm_serve_s_flags_as_vllm_does`,
  `test_it_won_t_start_where_vllm_won_t_or_where_it_can_t_follow`
- **Default chat-template kwargs.** `--default-chat-template-kwargs` must be a JSON object, or it won't start. Only
  `enable_thinking` is read (see "Reasoning"). docs/vllm.md, "Reasoning effort" · `served.py:_kwargs` ·
  `test_the_server_s_template_kwargs_are_the_default_a_request_overrides`,
  `test_it_won_t_start_where_vllm_won_t_or_where_it_can_t_follow`
- **Fingerprint.** `--fingerprint-mode` `full` (the default) and `hash` both give `vllm-<release>.0+fake-<hash8>` of the
  model and the flags; `custom` gives `--fingerprint-value`; `none` gives none; any other mode won't start.
  docs/vllm.md, "Fingerprint" · `served.py:_fingerprint` · `test_its_fingerprint_follows_its_setup_and_mode`
- **Model family.** Read from the model's name: `gpt-oss` is `harmony`, `qwen3` is `qwen3`, `mistral` is `mistral`,
  `gemma-4` and `medgemma-2` are `gemma4`, anything else none. It decides who reasons and who passes vLLM's check
  without a tool parser (docs/vllm.md, "Tools without a tool parser"). fake · `Served.family` ·
  `test_gpt_oss_always_reasons_and_harmony_takes_three_efforts`, `test_a_model_of_no_family_it_knows_doesn_t_reason`
- **Address.** `--host` (default `127.0.0.1`) and `--port` (default `12099`). fake defaults · `Served.of` ·
  `test_it_reads_vllm_serve_s_flags_as_vllm_does`
- **Other flags.** Read and ignored. fake · `served.py:_options` · untested
- **Model picking.** A request names a served name, or gets the first served model when it names none; any other name
  gets vLLM's 404, on 0.34 with its valid aliases. docs/vllm.md, "Errors" · `chat.py:pick` ·
  `test_it_answers_as_the_model_it_serves_or_not_at_all`

## Reasoning

- **Who reasons.** Harmony always. Qwen3 unless `enable_thinking` is false, and Gemma 4 only if it is true, from the
  server's default kwargs, then a `reasoning_effort` (true unless `none`), then the request's `chat_template_kwargs`,
  the last that sets it winning. No other family. docs/vllm.md, "Reasoning effort" · `chat.py:reasons` ·
  `test_qwen3_thinks_unless_told_not_to`, `test_the_server_s_template_kwargs_are_the_default_a_request_overrides`,
  `test_gpt_oss_always_reasons_and_harmony_takes_three_efforts`, `test_a_model_of_no_family_it_knows_doesn_t_reason`
- **No room to reason under a grammar.** Without `--reasoning-parser`, a request held to a grammar (a `json_schema` or
  `json_object` `response_format`, or `required` or named with a tool parser that constrains them) gets no reasoning. On
  0.34, so does one with `include_reasoning: false`, and Harmony reasons under a grammar with either parser.
  docs/vllm.md, "When the grammar starts" · `chat.py:_held`, `chat.py:_constrained` ·
  `test_without_a_reasoning_parser_a_grammar_leaves_no_room_to_reason`,
  `test_on_0_34_without_reasoning_a_grammar_holds_from_the_first_token`
- **Gemma 4 unheld.** On 0.34 with `--reasoning-parser`, a Gemma 4 let reason under a `response_format` answers without
  reasoning, and so unconstrained: the text answer, no reasoning. docs/vllm.md, "When the grammar starts" ·
  `chat.py:_unthought` · `test_on_0_34_gemma4_reasoning_under_a_schema_answers_unconstrained`
- **What it reasons.** One sentence naming each message's role and word count, and every field but `messages`, `model`,
  `stream` and `stream_options`. fake · `chat.py:reasoned`, `chat.py:_field` ·
  `test_it_thinks_about_the_fields_it_was_sent`
- **Harmony's efforts.** `reasoning_effort` `none` and anything but `high`, `medium`, `low` are refused. docs/vllm.md,
  "Harmony's efforts" · `chat.py:check` · `test_gpt_oss_always_reasons_and_harmony_takes_three_efforts`
- **Reasoning budget.** Refused without `--reasoning-parser` or `--reasoning-config`; else the reasoning is cut to
  `thinking_token_budget` tokens and the answer follows whole. docs/vllm.md, "Reasoning budget" · `chat.py:check`,
  `chat.py:respond` · `test_a_reasoning_budget_cuts_the_reasoning_short_where_reasoning_is_set_up`
- **Token limit.** `max_completion_tokens`, else `max_tokens`, spent on the reasoning first, then the answer; a cut
  finishes `length`. vLLM, unpinned · `chat.py:respond` · `test_max_tokens_are_spent_on_reasoning_first`
- **Where the reasoning goes.** Into `reasoning` with `--reasoning-parser`, or for Harmony with a tool parser. Otherwise
  into the content: `<think>\n…\n</think>\n\n` before the answer for Qwen3, `analysis…assistantfinal` for Harmony. The
  closing marker is left out when the tokens ran out before the answer. fake (unchecked, see "Not emulated") ·
  `chat.py:respond` · `test_without_a_reasoning_parser_the_reasoning_stays_in_the_content`
- **`include_reasoning: false`.** Separated reasoning is left out. docs/vllm.md, "Leaving the reasoning out" ·
  `chat.py:respond` · `test_it_leaves_the_reasoning_out_when_asked_to`

## Sampling

- **Temperature clamp.** 0 < `temperature` < 0.01 is logged with vLLM's warning and raised to 0.01. docs/vllm.md,
  "Temperature clamp" · `chat.py:temperature` · `test_only_an_exact_zero_temperature_is_greedy`
- **Greedy.** A temperature below 1e-5 after the clamp, so only an exact 0. docs/vllm.md, "Greedy" · `chat.py:respond`
  (`GREEDY_TEMP`) · `test_only_an_exact_zero_temperature_is_greedy`
- **The text answer.** `DIAGNOSES`, one per line: in order when greedy, else rotated by `seed`, else rotated at random.
  fake · `chat.py:_answer`, `ANSWER` · `test_only_an_exact_zero_temperature_is_greedy`

## Outputs

- **What it answers.** A tool call (see "Tools"), else a document, else the text answer. docs/vllm.md, "Required and
  named tool choices" · `chat.py:respond` · `test_held_or_shown_a_schema_it_answers_with_a_document_that_holds`
- **Held to a schema.** `response_format` `json_schema` gives its schema, `json_object` gives `{"type": "object"}`.
  docs/vllm.md, "Schemas as written" and "Auto tool choice beside a response format" · `chat.py:_schema` ·
  `test_held_or_shown_a_schema_it_answers_with_a_document_that_holds`
- **Shown a schema.** Without a schema from `response_format`, the first JSON object with a `type` or `properties` key
  in a system message, as a text-output skeleton shows it. fake · `chat.py:_shown_schema`, `chat.py:_shown` ·
  `test_held_or_shown_a_schema_it_answers_with_a_document_that_holds`
- **The document.** An instance of the schema, as JSON indented by 2. fake · `chat.py:respond` ·
  `test_held_or_shown_a_schema_it_answers_with_a_document_that_holds`
- **Schema instances.** Local `$ref`s are followed. Then `const`, the first `enum`, of `examples` the one the seed picks
  (`examples[seed % n]`, the first when greedy, one at random without a seed), the first non-null branch of
  `anyOf`/`oneOf`/`allOf` read together with the keywords beside it, as JSON Schema applies them, the first non-null of
  a type list. Objects get every property (a schema with `properties` and no `type` is an object), arrays `minItems`
  items (3 without it, at least 1) capped by `maxItems` (3 without it), strings `fake <key>` (`fake <key> <n>` in an
  array), integers and numbers `minimum` (else their place in an array, else 1), booleans `false`. Past 12 levels it
  gives `null`. docs/vllm.md, "Schemas as written" · `chat.py:instance`, `chat.py:_turn`, `chat.py:_resolve` ·
  `test_what_it_writes_follows_references_unions_and_counts` ·
  `src/chatddx/test/test_worlds.py:test_what_the_fake_writes_holds_to_each_data_set_s_schemas`, ·
  `test_seeded_examples.py:test_a_schema_s_examples_are_picked_by_the_seed_unless_greedy`

## Tools

- **Default `tool_choice`.** `auto` with `tools`, `none` without. vLLM, unpinned · `chat.py:tool_choice` ·
  `test_auto_calls_each_tool_once_then_answers`
- **Request checks.** `tools: []` is refused, on 0.34 taken as no tools, `auto` and `required` falling to `none`; a
  `tool_choice` without `tools` is refused, as are a named choice that names no tool offered, and any choice but `none`,
  `auto`, `required` or named. vLLM's messages and `param`, each release's own. vLLM, unpinned at 0.24; docs/vllm.md,
  "Request checks" at 0.34 · `chat.py:validate` · `test_a_tool_choice_must_name_a_tool_it_is_offered`,
  `test_on_0_34_its_refusals_read_as_0_34_s`, `test_on_0_34_no_tools_are_taken_as_none`
- **No tool parser.** `auto`, `required` and named are refused with vLLM's messages, except for Harmony and Mistral,
  whose tools go out unconstrained: no call, the text answer. `none` is accepted. docs/vllm.md, "Tools without a tool
  parser" · `chat.py:check`, `chat.py:_tool` · `test_without_a_tool_parser_tools_are_refused`,
  `test_without_a_tool_parser_harmony_goes_out_unconstrained`, `test_on_0_34_its_refusals_read_as_0_34_s` (Mistral
  untested)
- **Named.** Calls the named tool, over any `response_format`. docs/vllm.md, "Required and named tool choices" ·
  `chat.py:_tool` · `test_a_named_tool_is_called_and_stops`
- **Unconstrained on 0.34.** With `gemma4`'s parser, named and `required` call nothing and give the text answer, as a
  Gemma 4 may. docs/vllm.md, "Required and named tool choices" · `chat.py:_tool`, `Served.unconstrained` ·
  `test_on_0_34_gemma4_holds_no_tool_choice_to_a_call`
- **`required`.** Calls each tool but the last, in order, skipping those called in earlier assistant messages, then the
  last tool offered, which is the answer tool (`src/chatddx/factors/request.py:compile_request` offers it last), over
  any `response_format`. docs/vllm.md, "Required and named tool choices", order fake · `chat.py:_tool`,
  `chat.py:_called` · `test_required_calls_the_toolset_then_the_answer_tool_offered_last`
- **`auto`.** Calls the first tool not yet called, then gives the text answer; with a `response_format` it calls nothing
  and answers with the document, but on 0.34 with a structural-tag parser it calls first. docs/vllm.md, "Auto tool
  choice beside a response format", order fake · `chat.py:_tool`, `Served.tagged` ·
  `test_auto_calls_each_tool_once_then_answers`,
  `test_auto_with_a_response_format_answers_by_the_schema_and_calls_nothing`,
  `test_on_0_34_a_tagged_parser_calls_beside_a_response_format`
- **The call.** One per reply; its arguments are an instance of the tool's `parameters` (see "Outputs"), and its id is
  `chatcmpl-tool-fake-N`, N the calls in earlier assistant messages. The content is empty. fake · `chat.py:respond`,
  `chat.py:_call_id` · `test_a_named_tool_is_called_and_stops`,
  `test_a_tool_round_goes_from_the_toolset_to_the_answer_tool`
- **Finish.** `tool_calls` for a call under `auto` and `required`, `stop` under a named choice. docs/vllm.md, "Finishing
  with tool calls" · `chat.py:respond` · `test_a_named_tool_is_called_and_stops`,
  `test_required_calls_the_toolset_then_the_answer_tool_offered_last`, `test_auto_calls_each_tool_once_then_answers`

## Responses

- **Tokens.** A token is a word with the whitespace after it; `<think>` and `</think>` are tokens of their own. The
  prompt's tokens are the messages' text and the `tools` as JSON, split on whitespace. fake · `chat.py:_words`,
  `chat.py:_prompt_words`, `chat.py:_generated` · `test_it_returns_token_ids_only_when_asked`
- **Token ids.** A token's CRC-32 modulo `VOCABULARY`, so they change with the prompt. Given only with
  `return_token_ids: true`: `prompt_token_ids` and the choice's `token_ids`, the latter not on 0.34 with a parser and
  `include_reasoning: false`. docs/vllm.md, "Token ids" and "Leaving the reasoning out" · `chat.py:_ids`,
  `chat.py:completion`, `chat.py:_hides_ids` · `test_it_returns_token_ids_only_when_asked`,
  `test_on_0_34_without_reasoning_a_grammar_holds_from_the_first_token`
- **Usage.** `prompt_tokens`, `completion_tokens` and `total_tokens`, counted in the tokens above. fake counts ·
  `chat.py:_usage`, `chat.py:_counted` · `test_it_returns_token_ids_only_when_asked`
- **The completion.** `id` `chatcmpl-<hex>`, `object` `chat.completion`, `created`, `model` the first served name, one
  choice (`message` with `role`, `content`, `reasoning` and `tool_calls` when it calls; `logprobs` null,
  `finish_reason`, `stop_reason` null, `token_ids`), `usage`, `system_fingerprint`, `prompt_token_ids`. docs/vllm.md,
  "Token ids" and "Fingerprint" · `chat.py:completion` · `test_it_answers_whole_when_asked_not_to_stream`,
  `test_it_returns_token_ids_only_when_asked`
- **The stream.** Server-sent events: an opening chunk with `{"role": "assistant", "content": ""}`, a chunk for each
  reasoning token (`reasoning`), each content token and each runaway newline; for each call, a chunk with its index, id,
  type, name and empty arguments, then a chunk for each token of its arguments; a finish chunk with an empty delta; with
  `include_usage`, a usage chunk with no choices; then `data: [DONE]`. vLLM, unpinned · `chat.py:stream` ·
  `test_it_streams_the_reasoning_then_the_answer_then_the_usage`,
  `test_it_streams_a_call_as_its_name_then_its_arguments`,
  `test_it_streams_calls_made_at_once_one_after_another_by_their_index`
- **Streamed token ids.** `prompt_token_ids` on the opening chunk only; `token_ids` on each token's chunk. docs/vllm.md,
  "Token ids" · `chat.py:stream` · `test_it_streams_the_prompt_s_token_ids_in_its_first_chunk_only`
- **Streamed fingerprint.** On the finish chunk, or on the usage chunk with `include_usage`. docs/vllm.md, "Fingerprint"
  · `chat.py:stream` · `test_it_streams_the_reasoning_then_the_answer_then_the_usage`
- **Continuous usage.** `continuous_usage_stats`, with `include_usage` only, puts the running usage on every chunk.
  vLLM, unpinned · `chat.py:stream` · `test_asked_for_it_it_counts_the_usage_on_every_chunk_as_it_goes`
- **Runaway.** With `--runaway`, an answer that would finish `stop` goes on with newlines, a token each, until
  `max_tokens` or the context (`max_model_len` less the prompt) runs out, and finishes `length`. A document loses its
  closing brace first. A call or an answer already cut short doesn't run away. As gpt-oss does on malborg at times. fake
  · `chat.py:respond`, `Reply.runaway` · `test_running_away_it_answers_then_writes_newlines_till_max_tokens_run_out`,
  `test_running_away_with_no_max_tokens_it_writes_till_the_context_runs_out`,
  `test_a_call_or_an_answer_cut_short_doesn_t_run_away`, `test_held_to_a_schema_it_runs_away_before_the_closing_brace`,
  `test_served_it_runs_away_when_told_to`

## HTTP

- **`POST /v1/chat/completions`.** A JSON object, answered by a completion or, with `stream: true`, a
  `text/event-stream`. A body that isn't a JSON object gets 400 `BadRequestError`. vLLM, unpinned ·
  `server.py:_Handler.do_POST`, `server.py:_request` · `test_it_serves_chat_completions_over_http`,
  `test_it_streams_over_http`, `test_it_refuses_as_vllm_does_with_its_status_and_error`
- **Errors.** vLLM's error body, with its status. docs/vllm.md, "Errors" · `chat.py:Failure`, `server.py:_Handler._json`
  · `test_it_refuses_as_vllm_does_with_its_status_and_error`
- **`GET /v1/models`.** A card for each served name. docs/vllm.md, "Models listed" · `server.py:models` ·
  `test_it_lists_what_it_serves_says_its_version_and_is_healthy`
- **`GET /version`.** `{"version": "<release>.0+fake"}`. vLLM, unpinned · `server.py:got`, `Served.version` ·
  `test_it_lists_what_it_serves_says_its_version_and_is_healthy`, `test_it_says_the_release_it_answers_as`
- **`GET /health`.** 200, no body. vLLM, unpinned · `server.py:got` ·
  `test_it_lists_what_it_serves_says_its_version_and_is_healthy`
- **Anything else.** 404 `{"detail": "Not Found"}`. A query string and a trailing `/` are ignored. vLLM, unpinned ·
  `server.py:got`, `server.py:_Handler.do_POST` · `test_it_serves_nothing_else`
- **Pace.** `--delay S` between streamed tokens (0.03 by default on the command line, none for `server.server`). fake ·
  `server.py:_Handler._next_token`, `src/chatddx/cli.py` ·
  `test_a_client_that_hangs_up_is_heard_at_once_and_its_request_aborted`
- **Hang-up.** A client that hangs up mid-stream is heard from the socket while the next token waits, and the stream
  stops, logged, through the logger `chatddx.fake_vllm.server`, as `aborted: the client hung up after N tokens`. vLLM,
  no item · `server.py:_Handler._next_token`, `server.py:_Handler._sent` ·
  `test_a_client_that_hangs_up_is_heard_at_once_and_its_request_aborted`
- **Won't start.** A refused set-up exits with `the fake vLLM won't start: …`. docs/vllm.md, "Auto tool choice without a
  parser" · `server.py:run` · `test_the_command_won_t_start_what_vllm_wouldn_t`
- **Several models.** `server.server` serves several `Served`, picked by name; `chatddx fake-vllm` serves one. fake ·
  `server.py:server`, `chat.py:pick` ·
  `src/chatddx/test/test_worlds.py:test_each_fake_answers_each_skeleton_or_refuses_it_as_vllm_would` (picked through
  `accept`; untested over HTTP)

## Scripts

`chatddx fake-vllm --script PATH`, or `serving(…, script=…)`, answers each chat request with the next `[[turn]]` of a
TOML script instead of deciding the reply itself, after the same checks. A turn has `reasoning`, `content`, `tool_calls`
(each a `name` and `arguments`, a table or a JSON string), `finish`, `runaway` (newlines after the content), `hang_up`
(tokens streamed before the server goes away; an unstreamed request gets no answer), `hold` (tokens streamed before the
stream waits for the client to hang up or the script to be released; an unstreamed request waits unanswered) and
`status` (an error answered instead, `content` its message); a request past the last turn gets 500. A file may hold
other keys; the fake reads only `turn`.

- **Turns in order.** Each request takes the next turn, streamed or not, as `chat.py:stream` and `chat.py:completion`
  shape a reply. Its finish is `finish`, else `length` after a runaway, `tool_calls` with calls, `stop` otherwise. fake
  · `script.py:Script.next`, `chat.py:scripted`, `server.py:_Handler._reply` ·
  `test_each_request_is_answered_with_the_script_s_next_turn`
- **Reasoning placed.** A turn's reasoning goes where the server puts it: separated with a reasoning parser, else in the
  content, in `<think>` or Harmony's channels. vLLM, unpinned · `chat.py:_placed` ·
  `test_a_scripted_thought_goes_where_the_server_puts_reasoning`
- **Held open.** A turn's `hold` keeps its stream open, neither ended nor gone, until the client hangs up, as a
  generation that hasn't ended would, or until `Script.release` lets every held turn go on; a turn hangs up or holds,
  not both. fake · `server.py:_Handler._released` · `test_a_held_turn_waits_for_the_client_to_hang_up`,
  `test_a_held_turn_goes_on_once_its_script_is_released`
- **Checked first.** A request the fake refuses gets its refusal and takes no turn. fake · `server.py:_Handler._reply` ·
  `test_a_scripted_request_still_meets_vllm_s_checks`
- **Read whole.** A script without turns, a turn with a key it doesn't know, or a value of the wrong kind is refused
  when it is read. fake · `script.py:turn`, `script.py:Script.of` · `test_a_script_says_what_it_can_t_read`

## Not emulated

- Abbreviated flags (docs/vllm.md, "Flag spelling and config files") aren't expanded, and bare arguments (docs/vllm.md,
  "The bare argument") aren't refused: the fake can't tell a flag that takes a value from one that doesn't.
- `--config FILE` (docs/vllm.md, "Flag spelling and config files") is refused, not read.
- The request keys that go around the settings (docs/vllm.md, "Request keys around the settings"), `n` > 1, `stop`,
  `logprobs`, `echo`, and the sampling settings beyond `temperature` and `seed` are ignored.
- `required` makes one call per reply, where vLLM's grammar allows several (docs/vllm.md, "Required and named tool
  choices").
- On 0.34, `VLLM_ENFORCE_STRICT_TOOL_CALLING` isn't read; a structural-tag parser is always strict, and its call syntax
  is the fake's own.
- A prompt longer than the context, or a `max_tokens` past it, isn't refused (docs/vllm.md, "Context bounds").
- The document varies with the seed only where its schema has `examples`.
- The fake streams over HTTP/1.0 and ends a stream by closing the connection; vLLM, on uvicorn, streams over HTTP/1.1 in
  chunks.
- A document holds to the sample's schemas, not to every schema, as a grammar would make it: `minItems` above 3 is met
  only with a `maxItems`, and `maximum`, `exclusiveMinimum`, `multipleOf` and the string keywords are ignored
  (`chat.py:instance`).
- Unchecked against vLLM: gpt-oss without any parser answers `analysis…assistantfinal…`, taking Harmony's channel
  markers to be special tokens skipped in detokenizing; and Harmony with a tool parser but no reasoning parser still
  separates the reasoning.

## Extending

1. If it's vLLM's behaviour, pin it first in docs/vllm.md: under "Both releases" or its release, in the topic it belongs
   to, or a new one, with permalinks into the release it was read at.
2. Code it where its stage is:
   - a `vllm serve` flag: a field on `Served`, read in `Served.of` (`_one` and `_int` for values, `Refused` to stop the
     start);
   - a refusal from the request alone: `chat.py:validate`; one that depends on the set-up: `chat.py:check`;
   - what the model reasons or answers: `chat.py:respond`, with a field on `Reply` when the response must carry it;
   - a model's own behaviour: `Served.family` and the matches on it in `chat.py`;
   - a response field: `chat.py:completion`, and `chat.py:stream` for the same field streamed;
   - an endpoint: `server.py:got` for `GET`, `server.py:_Handler.do_POST` for `POST`;
   - an option of the fake's own: `fake-vllm` in `src/chatddx/cli.py`, through `server.py:run` and `server.py:server`.
3. Test it in the section of `test/test_fake_vllm.py` it belongs to, or in `test/test_fake_vllm_server.py` when it needs
   HTTP.
4. Add its entry to the matching section above, in the same shape, and take it off "Not emulated":
   ```
   - **<behaviour>.** <what the fake does>.
     <item N | vLLM, unpinned | fake> · `<module>.py:<name>` · `<test>` | untested
   ```

# vLLM

vLLM is used for running local models within our control. This doc pins, topic by topic, what chatddx relies on of it,
as read in its source at each release chatddx runs (`src/chatddx/factors/engine.py:LINTED`). The lints follow it
(`src/chatddx/factors/lint.py`), and so does the fake vLLM, release by release (docs/parts/fake_vllm.md).

A topic is a heading, cited by it, as docs/vllm.md, "Errors", whatever the release. Under "Both releases" it stands for
0.24 and 0.34 alike, its links into 0.24 inline and into 0.34 on its "0.34:" line; under "0.24" or "0.34" it says what
that release adds to it, or has instead. A heading is kept once cited, and a new topic takes one of its own. Links into
0.24 are whole; links into 0.34 are relative to https://github.com/vllm-project/vllm/blob/v0.34.0/, and a bare `#L…` is
in the file linked before it.

## Both releases

The request's bounds are what the facts about a model narrow by (see "Reasoning budget" and "Context bounds";
`src/chatddx/factors/engine.py:BOUNDED`, docs/parts/facts.md).

### Token ids

ChatCompletionResponse.prompt_token_ids is a top-level list[int] | None, set only when request.return_token_ids is true
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L129,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L1070-L1072). In a
stream, `prompt_token_ids` comes in the first chunk only, and each chunk's choice carries its delta's `token_ids`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L375-L382,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L510-L521).

- 0.34: `vllm/entrypoints/openai/chat_completion/protocol.py#L130`,
  `vllm/entrypoints/openai/chat_completion/serving.py#L1158-L1160`, `#L611-L622`.

### Temperature clamp

0 < temperature < 1e-2 is logged and raised to 1e-2 (_MAX_TEMP)
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/sampling_params.py#L428-L438).

- 0.34: `vllm/sampling_params.py#L564-L572`.

### Greedy

Greedy is temperature < 1e-5, checked after the clamp, so only an exact 0 is greedy; that matches Skeleton.greedy.

- 0.34: `vllm/sampling_params.py#L872-L873`.

### Schemas as written

Schemas with `$defs` and `$ref` are constrained as written; nothing needs inlining. A `response_format` `json_schema`
becomes the structured-output schema as is
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L595-L598). A
named `tool_choice` uses the tool's `parameters` as the root schema, so `#/$defs/…` resolve against it
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/tool_parsers/utils.py#L265-L296). The default backend `auto`
tries xgrammar and falls back to llguidance on any validation error
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/sampling_params.py#L967-L1005); xgrammar's unsupported-feature
list doesn't include `$ref`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/v1/structured_output/backend_xgrammar.py#L225-L269). Checked:
xgrammar 0.2.1 and 0.2.8 (both ends of 0.24's pinned range,
https://github.com/vllm-project/vllm/blob/v0.24.0/requirements/common.txt#L29; 0.34 pins 0.2.8) compile the sample's
`management_plan_v1.json` to the same grammar as its inlined copy, up to rule names. So xgrammar, not the fallback,
constrains it.

- 0.34: `vllm/entrypoints/generate/base/protocol.py#L192-L195`, `vllm/sampling_params.py#L1393-L1444`,
  `vllm/v1/structured_output/backend_xgrammar.py#L362-L476`, `requirements/common.txt#L32`.

### Tools without a tool parser

Without `--enable-auto-tool-choice` and `--tool-call-parser` there is no tool parser
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/parser/parser_manager.py#L35-L36, built for the request checks
at https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L235-L241), and a request
whose `tool_choice` is `auto`, `required` or named is refused
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L345-L368). All three need
both flags, although the message for `required` and named names only `--tool-call-parser`. The exceptions are gpt-oss
(harmony) and Mistral tokenizers, which pass that check; their request then goes out with the tools unconstrained, since
the tool's schema reaches the grammar only through a tool parser's `adjust_request`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L946-L966,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/parser/abstract_parser.py#L455-L464).

- 0.34: `vllm/parser/parser_manager.py#L34-L35`, `vllm/renderers/online_renderer.py#L262-L292`, `#L855-L888`.

### When the grammar starts

The reasoner comes only from `--reasoning-parser`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/engine/arg_utils.py#L2257-L2259), and without one the grammar's
bitmask applies from the first token
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/v1/structured_output/__init__.py#L305-L323).

- 0.34: `vllm/engine/arg_utils.py#L2240-L2241`, `vllm/v1/structured_output/__init__.py#L107-L113`, `#L301-L320`.

### Reasoning budget

A request with `thinking_token_budget` is refused unless reasoning is set up: `--reasoning-parser` and/or
`--reasoning-config` (https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/v1/engine/input_processor.py#L102-L111).

- 0.34: `vllm/v1/engine/input_processor.py#L191-L199`.

### Flag spelling and config files

Flag names accept `_` for `-`, up to their first `.`, so `--tool_call_parser` is `--tool-call-parser`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L301-L320). Only the two-token form of
`--config FILE` (an exact match,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L298-L299) pulls arguments from a YAML
file, spliced in before the rest of the command line, so the command line wins
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L489-L497). `--config=FILE` is accepted
by the parser (https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/cli_args.py#L368-L372) and then
ignored.

Flag names may also be abbreviated. `FlexibleArgumentParser` keeps argparse's default `allow_abbrev`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L128-L134), so an unambiguous prefix
stands for the whole flag, and for a flag given twice the last one wins: `--served-model x` after
`--served-model-name <digest>` serves the model as `x`, and `--revis r` sets `--revision`. An ambiguous prefix is
refused: `--chat-templ` could be `--chat-template` or `--chat-template-content-format`. `LocalEngine.argv` refuses
prefixes of the flags it may not use (`src/chatddx/factors/engine.py:_abbreviations`).

- 0.34: `vllm/utils/argparse_utils.py#L371-L392`, `#L551-L600`, `#L170-L180`.

### The bare argument

`vllm serve` takes one optional bare argument, the model (`model_tag`, `nargs="?"`,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/cli_args.py#L347-L352), which then replaces
`--model` (https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/cli/serve.py#L52-L53). A `--model` option
is moved to the front as that argument
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L251-L283), so any other bare argument,
including everything after `--`, fails with `unrecognized arguments`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/utils/argparse_utils.py#L429) and the server doesn't start.
`LocalEngine.argv` refuses bare arguments that can't be a flag's value
(`src/chatddx/factors/engine.py:_bare_arguments`).

- 0.34: `vllm/entrypoints/common/cli_args.py#L439-L444`, `vllm/entrypoints/cli/serve.py#L56-L57`,
  `vllm/utils/argparse_utils.py#L325-L357`.

### Request keys around the settings

A chat-completion request accepts keys beyond the OpenAI API
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L193), four of
which go around other settings: `chat_template` replaces the server's chat template for the request (#L317),
`structured_outputs` constrains the output beside `response_format` (#L344), `return_prompt_text` puts the templated
prompt in the response (#L385), and `prompt_logprobs` returns logprobs for the prompt's tokens (#L266). A passthrough
chunk may not set them (`src/chatddx/factors/request.py:BYPASS_KEYS`).

- 0.34: `vllm/entrypoints/serve/engine/protocol.py#L37-L39`, `vllm/entrypoints/openai/chat_completion/protocol.py#L309`,
  `#L372`, `#L399`, `#L477`.

### Errors

Errors come as `{"error": {"message", "type", "param", "code"}}`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/engine/protocol.py#L60-L68). A request for a
model the server doesn't serve gets 404, `NotFoundError`, param `model`; a request without a model gets the served one
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/models/serving.py#L53-L62).

- 0.34: `vllm/entrypoints/openai/models/serving.py#L53-L61`.

### Models listed

`GET /v1/models` lists each served name, with `root` the model's path and the server's `max_model_len`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/models/serving.py#L64-L76). With
`--served-model-name <engine digest>`, `id` is the digest and `root` the repo.

- 0.34: `vllm/entrypoints/openai/models/serving.py#L63-L76`.

### Fingerprint

Non-streaming responses carry `system_fingerprint`, by default `vllm-<version>-<hash8>` of the server's config, computed
once at start (https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/engine/serving.py#L87-L98,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/utils/fingerprint.py#L48). A stream carries it
on its last chunk: the finish chunk, or the usage chunk when `include_usage` is on
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L733-L740,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L776).
`--fingerprint-mode none` leaves it out, and `custom` takes `--fingerprint-value`.

- 0.34: `vllm/entrypoints/serve/utils/fingerprint.py#L42-L80`,
  `vllm/entrypoints/openai/chat_completion/serving.py#L836-L845`, `#L913-L922`.

### Reasoning effort

A `reasoning_effort` also sets the chat template's `enable_thinking` (true unless it is `none`), when the request's own
`chat_template_kwargs` don't set it
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L492-L498). For
Qwen3, `reasoning_effort: none` turns reasoning off.

- 0.34: `vllm/entrypoints/openai/chat_completion/protocol.py#L666-L667`.

### Harmony's efforts

Harmony (gpt-oss) refuses `reasoning_effort: none` with 400
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L554-L555), and any effort
but `high`, `medium` and `low`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/parser/harmony_utils.py#L122-L128).

- 0.34: `vllm/renderers/online_renderer.py#L585-L589`, `vllm/entrypoints/openai/parser/harmony_utils.py#L68-L72`,
  `#L124-L132`.

### Finishing with tool calls

A response that calls tools finishes with `tool_calls` under `auto` and `required`, and with `stop` under a named
`tool_choice`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L700-L706,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L987-L992).

- 0.34: `vllm/entrypoints/serve/utils/tool_calls_utils.py#L41-L59`.

### Auto tool choice without a parser

`--enable-auto-tool-choice` without a registered `--tool-call-parser` stops the server at start
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/api_server.py#L501-L507).

- 0.34: `vllm/entrypoints/common/cli_args.py#L561-L563`, `vllm/parser/parser_manager.py#L47-L52`.

### Leaving the reasoning out

`include_reasoning: false` leaves the reasoning out of the response, when a parser separates it
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/serving.py#L882-L883).

- 0.34: `vllm/entrypoints/openai/chat_completion/message_assembly.py#L53-L54`.

### Harmony's date

A gpt-oss chat completion starts with Harmony's system message, which holds the current date unless
`VLLM_SYSTEM_START_DATE` is set, so the same request is a different prompt each day
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/parser/harmony_utils.py#L132-L138, called
with no date by `build_harmony_preamble`,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/parser/harmony_utils.py#L332-L339, for every
chat request, https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L557-L563).

- 0.34: `vllm/entrypoints/openai/parser/harmony_utils.py#L134-L140`, `vllm/renderers/online_renderer.py#L592`.

### Harmony over the chat template

A model whose `model_type` is `gpt_oss` is rendered with Harmony and never with its chat template, `--chat-template`
included (https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L234,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/serve/render/serving.py#L377-L400). So a gpt-oss
engine's `chat_template` pins nothing, and what shapes its prompt is the `openai-harmony` package in the runtime
closure.

- 0.34: `vllm/renderers/online_renderer.py#L187`, `#L301-L327`.

### Context bounds

A prompt longer than `--max-model-len` is refused, and `max_tokens` above it too; below it, `max_tokens` is cut to what
the prompt leaves, so that an answer runs out with `length` rather than being refused. Read at 0.34 only.

- 0.34: `vllm/entrypoints/serve/utils/api_utils.py#L234-L270`, `vllm/renderers/params.py#L271-L283`.

## 0.24

### When the grammar starts

With `--reasoning-parser`, structured output waits for the end of reasoning, whatever the request
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/v1/structured_output/__init__.py#L305-L323).

### Required and named tool choices

`tool_choice: required` constrains the answer to a JSON array of at least one `{name, parameters}` call, any of the
tools, and a named choice to the tool's parameters. Either way the tool parser replaces any `response_format`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/tool_parsers/abstract_tool_parser.py#L119-L148,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/tool_parsers/utils.py#L247-L298).

### Auto tool choice beside a response format

`tool_choice: auto` adds no grammar
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/tool_parsers/utils.py#L297-L298), so with a `response_format`
the whole answer is constrained to that schema and the model can't write a tool call. The request isn't refused:
structured outputs go with `auto` and `required`
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/chat_completion/protocol.py#L759-L768).

### Errors

A model not served gets "The model `X` does not exist."
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/entrypoints/openai/models/serving.py#L53-L62).

### Offline snapshots

With `HF_HUB_OFFLINE`, a model given as a Hugging Face ID is resolved to its snapshot with
`snapshot_download(repo_id, revision, local_files_only=True)` and no file patterns
(https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/engine/arg_utils.py#L759-L766,
https://github.com/vllm-project/vllm/blob/v0.24.0/vllm/transformers_utils/repo_utils.py#L225-L242); a model given as a
directory is read as it is. huggingface_hub keeps the commit's file listing from the download
(`<repo>/trees/<commit>.json`), and offline it refuses a snapshot that lacks any listed file the call's patterns select,
with `IncompleteSnapshotError` (huggingface_hub `_snapshot_download.py:_raise_if_incomplete_snapshot`). So a snapshot
downloaded with `--exclude` doesn't start from its ID.

## 0.34

Read at `v0.34.0`, as aquaman runs it. Unread here: the stream's chunk shape beyond its token ids and fingerprint,
`/version`, `/health`, other paths, and `--api-key` beyond its 401 body
(`vllm/entrypoints/serve/middleware/authenticate.py#L60`).

### Token ids

Beside them, `prompt_text`, with `return_prompt_text`; and the choice's `token_ids`
(`vllm/entrypoints/openai/chat_completion/protocol.py#L157`).

### Schemas as written

`auto` falls back to outlines for a schema llguidance can't take either (`vllm/sampling_params.py#L1393-L1444`).

### Tools without a tool parser

Harmony takes any `response_format` as a structural tag on the final channel, leaving the analysis channel free
(`vllm/renderers/online_renderer.py#L535-L552`, `vllm/parser/harmony.py#L535-L579`), so gpt-oss reasons under a grammar.

### When the grammar starts

With `--reasoning-parser`, the front end decides from the rendered prompt where the grammar starts
(`vllm/entrypoints/openai/chat_completion/protocol.py#L626-L643`): `include_reasoning: false` starts it at the first
token; otherwise it starts where the parser finds reasoning over (`vllm/parser/engine/parser_engine.py#L733-L752`), and
the qwen3 and gemma4 parsers wait for the end of reasoning only when the request's `enable_thinking` is true
(`vllm/parser/qwen3.py#L203`, `vllm/parser/gemma4.py#L361`, `#L484`). A Gemma 4 that is let reason, yet answers without
opening its thought channel, is never held to the grammar: the parser's own note (`gemma4.py#L566-L570`) says it may.

### Reasoning budget

`--reasoning-parser` alone sets reasoning up (`vllm/engine/arg_utils.py#L3148-L3153`), with the parser's own start and
end of reasoning (`vllm/parser/engine/parser_engine.py#L205-L211`). Spent, the budget forces the end of reasoning,
counted from its latest start, a chat template's in the prompt included
(`vllm/v1/worker/gpu/sample/thinking_budget.py#L136-L260`). Checked on Qwen3.8-27B-NVFP4 with
`--reasoning-parser=qwen3`: a budget of 64 ended its reasoning at token 63, and the answer followed whole.

### Required and named tool choices

It depends on the tool parser. One that reads calls as JSON constrains as 0.24 does
(`vllm/tool_parsers/abstract_tool_parser.py#L122-L175`, `vllm/tool_parsers/utils.py#L425-L446`, `#L449-L490`). One with
an xgrammar structural tag (`hermes`, `qwen3_coder`, `llama` and others) holds `required` and named to its own call
syntax instead and drops the `response_format` with a warning (`abstract_tool_parser.py#L68-L74`,
`vllm/parser/abstract_parser.py#L513-L615`); `VLLM_ENFORCE_STRICT_TOOL_CALLING=0` turns that off. `gemma4` has neither:
`required` and named go out unconstrained, and the model calls a tool or not as it likes
(`vllm/tool_parsers/gemma4_engine_tool_parser.py#L14-L42`).

### Auto tool choice beside a response format

It depends on the tool parser. With a structural tag, `auto` and a `response_format` become one grammar of either a call
or the document, so a tool can be called (`vllm/parser/abstract_parser.py#L559-L606`). Without one, `gemma4` included,
it is as 0.24's, logged as "Tool calls are not constrained for tool_choice=auto with structured outputs"
(`abstract_parser.py#L587-L594`).

### The bare argument

`--served-model-name` with the model given neither as the bare argument nor in `--config` stops the server
(`vllm/utils/argparse_utils.py#L358-L369`).

### Request keys around the settings

A fifth key goes around the prompt: `kv_transfer_params` with `prompt_token_ids` is fed to the engine as the prompt,
untemplated (`vllm/renderers/online_renderer.py#L113-L160`), so a passthrough chunk may not set it either. Keys new
since 0.24: `watermarking`, `logprob_token_ids`, `session_id`, `return_weight_versions`, `routed_experts_prompt_start`,
`return_token_offsets`, `mm_payload`, `return_mm_kwargs`, `ec_transfer_params` and `stream_interval`.

### Errors

A model not served gets "The model `X` does not exist. Valid aliases: A, B."
(`vllm/entrypoints/serve/engine/serving.py#L49-L85`).

### Fingerprint

`full` adds `-tpN`, `-ppN`, `-dpN` or `-epN` where that parallelism is above 1.

### Reasoning effort

`reasoning_effort` also reaches the template as itself, and `--reasoning-effort-map` rewrites it first
(`vllm/entrypoints/openai/chat_completion/protocol.py#L651-L659`, `vllm/renderers/params.py#L53-L61`).

### Finishing with tool calls

`tool_calls` only for a choice that calls and stopped on its own: a call cut by `length` stays `length`.

### Leaving the reasoning out

It also drops the choice's `token_ids` and `logprobs` (`vllm/entrypoints/openai/chat_completion/serving.py#L1032-L1035`,
`#L1080`), and starts a grammar at the first token (see "When the grammar starts").

### Offline snapshots

Offline, a model ID is resolved with `ignore_patterns="*"` (`vllm/engine/arg_utils.py#L940-L963`,
`vllm/transformers_utils/repo_utils.py#L286-L304`), so the call selects no file and a snapshot downloaded with
`--exclude` should start from its ID. Unchecked against the huggingface_hub in aquaman's closure.

### Request checks

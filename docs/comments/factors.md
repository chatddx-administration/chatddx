# Comments in `factors`

Written by `chatddx-dev index` from the comments in `[parts.factors]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `src/chatddx/factors/base.py:_walk`

```
# pyright: ignore[reportDeprecated]
```

## `src/chatddx/factors/base.py:Component._storable`

```
# Accommodating for jsonb, which the store keeps each component as and which can't
# hold U+0000 (src/chatddx/store/migrations/0001-t0-factor.sql).
```

## `src/chatddx/factors/base.py:Component.cross_check`

```
# pyright: ignore[reportUnusedParameter]
```

## `src/chatddx/factors/base.py:Component.schema_version`

```
# Policy: bump when an existing field's meaning or default changes; additive fields
# don't. A bump adds the upgrade from the version before to `upgrades`, so that
# what is stored at it stays readable.
```

## `src/chatddx/factors/cases.py:CleanupOp`

```
# Policy: each op name pins one behavior; a changed behavior gets a new name.
```

## `src/chatddx/factors/engine.py:_abbreviations`

```
# Accommodating for vLLM's parser, which expands an unambiguous prefix of a flag to the
# whole flag.
```

## `src/chatddx/factors/engine.py:_bare_arguments`

```
# Accommodating for `vllm serve`, which takes the model as its one bare argument, which
# the start-up script gives, so another bare argument stops vLLM from starting. One that
# follows a flag written without "=" may be that flag's value; telling them apart needs
# vLLM's list of flags.
```

## `src/chatddx/factors/engine.py:_flag`

```
# Accommodating for vLLM, which reads "_" as "-" in a flag's name, up to its first "."
# (FlexibleArgumentParser).
```

## `src/chatddx/factors/engine.py:_READS_DATE`

```
# Accommodating for templates that insert the current date, which make the prompt depend
# on when a run happens.
```

## `src/chatddx/factors/engine.py:BOUNDED`

```
# Provenance: the vLLM releases whose source has --max-model-len bound a request and
# thinking_token_budget refused without --reasoning-parser or --reasoning-config
# (docs/vllm.md, "Reasoning budget" and "Context bounds").
```

## `src/chatddx/factors/engine.py:flag_value`

```
# Accommodating for vLLM, where the last of a flag given twice wins.
```

## `src/chatddx/factors/engine.py:LINTED`

```
# Provenance: the vLLM releases whose source docs/vllm.md reads topic by topic.
```

## `src/chatddx/factors/engine.py:LocalModel.name`

```
# Dependency: facts are keyed by it, as by a remote model's.
```

## `src/chatddx/factors/facts.py:ModelFacts._narrowed_context`

```
# Policy: the model's own context is kept only where its engines serve a shorter
# one, so that a reasoning budget is asked for where the context is narrowed.
```

## `src/chatddx/factors/gatherer.py:gather`

```
# Policy: fills go by their trials, so that the same runs gather alike whatever
# their fills' keys and the order they were found in.
```

## `src/chatddx/factors/gathering.py:BASELINE`

```
# Policy: the shape of a configuration's baseline on the World's baseline cases, an
# original of one replicate and a repeat of its seed, fewer than a review's as it spans
# many cases.
```

## `src/chatddx/factors/gathering.py:CENTER_KINDS`

```
# Dependency: every kind but a gathering, src/chatddx/factors/kinds.py:KINDS.
```

## `src/chatddx/factors/gathering.py:REVIEW`

```
# Policy: the shape of a review of a case, an original of three replicates under seeds
# drawn and a repeat of its third seed, which tells whether what it answered reproduces.
```

## `src/chatddx/factors/kinds.py:KINDS`

```
# Dependency: the only kinds stored bytes are read as.
# src/chatddx/catalog/model.py:THREAD_KINDS threads all but cases, compilations and
# gatherings, and src/chatddx/factors/gathering.py:CENTER_KINDS holds all but gatherings.
```

## `src/chatddx/factors/lint.py:_openai_takes`

```
# Provenance: OpenAI's migration guides for GPT-6.1 and GPT-6.2: Chat Completions takes
# temperature and top_p only without reasoning, and tools of GPT-6 Luna alone, likewise.
```

## `src/chatddx/factors/lint.py:_TAGGED_034`

```
# Provenance: docs/vllm.md, "Required and named tool choices" and "Auto tool choice
# beside a response format", at 0.34, for the tool parsers read there; the others' are
# left unlinted. A parser with a structural tag holds a call to its own syntax, and lets
# auto call beside a response_format, unless the engine sets
# VLLM_ENFORCE_STRICT_TOOL_CALLING off; gemma4 holds required and named to nothing.
```

## `src/chatddx/factors/lint.py:_thinks`

```
# Accommodating for vLLM 0.34, where reasoning_effort sets enable_thinking unless the
# request's chat_template_kwargs do, and the server's --default-chat-template-kwargs
# lie under both (docs/vllm.md, "Reasoning effort").
```

## `src/chatddx/factors/request.py:_unstrict`

```
# Accommodating for OpenAI's API, whose strict mode refuses a schema that leaves a
# property optional or an object open.
```

## `src/chatddx/factors/request.py:BYPASS_KEYS`

```
# Policy: vLLM request keys that would replace the engine's chat template or the prompt
# itself, constrain the answer outside the output contract, or put the prompt's text in
# the stored response (docs/vllm.md, "Request keys around the settings").
```

## `src/chatddx/factors/request.py:fitted`

```
# Dependency: frontend/src/lib/compose/logic.ts:fitted fits the same way as it's composed.
```

## `src/chatddx/factors/request.py:SchemaOp`

```
# Policy: as with CleanupOp (cases.py), each op name pins one behavior; a changed
# behavior gets a new name.
```

## `src/chatddx/factors/request.py:traced`

```
# Policy: guidance goes where it's inserted, or else after the instructions, in this
# order.
```

## `src/chatddx/factors/response.py:REASONING`

```
# Accommodating for servers: vLLM 0.24 says `reasoning`, as the fake does; other
# OpenAI-compatible servers say `reasoning_content`.
```

## `src/chatddx/factors/scoring.py:FillOp`

```
# Policy: how a judge's slots are written out, one name per behavior as with CleanupOp
# (cases.py).
```

## `src/chatddx/factors/scoring.py:Scoring.voices`

```
# Policy: an expectation named in none has a voice on every view, so that a case one
# expectation speaks for alone is pinned by it alone.
```

## `src/chatddx/factors/scoring.py:View.offered_by`

```
# Policy: a view no judge reads picks text, so one whose selector reaches only
# objects or arrays isn't offered: a pattern would read their JSON, and match
# what a field beside the one meant says.
```

## `src/chatddx/factors/select.py`

```
# Scope: a selector picks the values a view compares: a JSON Pointer (RFC 6901), which
# picks at most one value, or a JSONPath query (RFC 9535) from a small subset: member
# names (`.name`, `['name']`), indexes (`[0]`, `[-1]`), wildcards (`.*`, `[*]`), and
# filters that test a relative path for existence (`[?@.critical]`) or compare it with a
# literal (`[?@.critical == true]`, `!=`). Within the subset, every RFC 9535
# implementation selects the same nodes. RFC 9535 leaves the order of an object's
# members open; this keeps the document's order.
```

## `src/chatddx/factors/select.py:SplitOp`

```
# Policy: splits applied to selected text, one name per behavior as with text-cleanup
# ops.
```

## `src/chatddx/factors/trial.py:replicates`

```
# Policy: a greedy request is sent without its seed, so a greedy trial's replicates are
# named by their positions, and the same greedy trial started twice is one trial.
```

## `src/chatddx/factors/trial.py:suggest_seeds`

```
# Accommodating for some servers, which require seeds within a signed 32-bit int.
```

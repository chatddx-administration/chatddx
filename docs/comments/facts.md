# Comments in `facts`

Written by `chatddx-dev index` from the comments in `[parts.facts]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `src/chatddx/facts/lint.py:_room`

```
# Policy: a request has the model's context at most, less its prompt, which varies by
# case, so what is told is what leaves no room whatever the prompt, and reasoning with
# no budget only where engines narrow the context, as elsewhere it rarely runs out.
```

## `src/chatddx/facts/models.py:_narrowed`

```
# Policy: facts are kept per model, so the engines serving one narrow them only where
# every one of them does, each a vLLM of `BOUNDED` whose flags say so.
```

## `src/chatddx/facts/models.py:Facts.load`

```
# Policy: a World's facts about a model take the place of the bundled ones, as its
# engines may serve the model otherwise, as with a shorter context.
```

## `src/chatddx/facts/models.toml`

```
# Provenance: the first two models' facts were the old inventory's llm facts (chatddx 7893656,
# src/chatddx/data/inventory/llms.toml), ported by hand.
```

```
# Provenance: Qwen/Qwen3.8-27B's model card, its sampling, efforts and context, with
# Inferact/Qwen3.8-27B-NVFP4's config.json and chat template at the revision aquaman serves.
```

```
# Non-evident: the chat template reads reasoning_effort itself, and refuses any but
# xhigh, medium and low, so it is passed as a template argument rather than the field.
```

```
# Provenance: google/medgemma-2-E4B-it's model card at the revision aquaman serves, its
# sampling, reasoning, size, context and licence, with its chat template, which is
# google/gemma-4-E4B-it's to the byte. Its config.json and generation_config.json are gated.
```

```
# Provenance: google/medgemma-2-26B-A4B-it's model card at the revision aquaman serves, its
# sampling, reasoning, size, context and licence, with its chat template, which is
# google/gemma-4-26B-A4B-it's to the byte, as is the architecture, whose config.json
# gives the context. Its own config.json and generation_config.json are gated.
```

```
# Provenance: OpenAI's model pages, its reasoning guide and its GPT-6.1 and GPT-6.2 migration
# guides, December 2026. Each defaults to medium, but for Sol, of which they say only that a
# new integration starts there; none has a sampling recommended, only temperature and top_p
# to be left out.
```

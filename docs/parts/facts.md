# Facts

The :Facts about models as people write them, in TOML, and the lints that read them. `src/chatddx/facts/models.py:Facts`
loads the bundled ones (`src/chatddx/facts/models.toml`) with a World's and any others named: a World's facts about a
model take the place of the bundled ones, and a model with facts in more than one file besides the bundled one is
refused. The engines a World plans narrow the facts about the model they serve where every one of them, a vLLM
`src/chatddx/factors/engine.py:BOUNDED` names, does (`Facts.served`): the context to the longest `--max-model-len` they
<<<<<<< signed
serve, and no thinking budget where none has a reasoning parser.
=======
serve, keeping the model's own as `own_context_length` where it is longer, and no thinking budget where none has a reasoning parser. Where the context is narrowed, thinking without a budget is told
(`facts.thinking_unbounded`), as it may leave no answer.
>>>>>>> @stamp

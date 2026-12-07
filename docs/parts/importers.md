# Importers

Reading what lies outside chatddx's control into a World's files. There is one, the :Engine import:
`chatddx import-engine` reads o11n's reports of the vLLM servers on a host, by URL or file
(`src/chatddx/importers/o11n.py:read`), makes a model, an engine, an endpoint and a host of each server
(`src/chatddx/importers/o11n.py:imported`), and writes them whole as an engines file and an :Include
(`src/chatddx/importers/o11n.py:engines_toml`, `src/chatddx/importers/o11n.py:endpoints_toml`), with the findings of
checking them as an inventory (`src/chatddx/importers/o11n.py:checked`).

A report (`o11n.vllm.report/2`) holds every server o11n enables on its host, running or not. Each server is reached at
the URL o11n gives it on `wg-data`, a name of its own, so one import declares every model a host may serve, and which of
them is served now is found at runtime (`src/chatddx/runner/online.py:Online`). A server o11n declares not to run is
written all the same, with a finding that nothing answers at it till it does (`src/chatddx/importers/o11n.py:_serving`);
one o11n serves on no VPN has no URL and is refused (`src/chatddx/importers/o11n.py:_url`).

A server whose chat template vLLM reads, and which isn't its model's own at the revision it serves, as the report
compares them, is refused and nothing is written (`src/chatddx/importers/o11n.py:_own`): a template that isn't the
model's is more often a fetch gone wrong, such as a redirect's body written as the template, than a choice.

# Inventory

Where one deployment's world is. A :World is a directory holding an :Inventory, the engines and model facts it adds, and
the data carried with it (`src/chatddx/inventory/world.py:World`). The inventory names the vignette sources, a directory
or the texts people type (`src/chatddx/inventory/sources.py:Source`), the endpoints, the hosts that run local engines,
and for now which endpoints are cleared for which sources, which handle each judge is bound to, which handle
configurations are made for and the tag of the cases a configuration's baseline runs on
(`src/chatddx/inventory/inventory.py:Inventory`). It is checked against the engines its endpoints serve
(`src/chatddx/inventory/check.py:check`), and says what starting a local engine's endpoint takes
(`src/chatddx/inventory/serving.py:start_up`).

An endpoint may name the `people` it is open to, by login (`src/chatddx/inventory/inventory.py:EndpointSpec`); without,
it is open to all. A person's bench holds the inventory as it is open to them
(`src/chatddx/inventory/inventory.py:Inventory.open_to`, `src/chatddx/bench/seen.py:Seen`), so that to anyone else the
endpoint isn't there: its model isn't offered, and a run or a judge's call at it is refused, in the portal, the API, the
repl and the worker alike. What was answered there is seen as any run is. A login misspelled is said by nothing.

A remote endpoint may ask for each person's `own_key` at a service, in place of a `credential`: the key they keep under
"Your keys" in the portal (`src/chatddx/portal/keys.py`), which is sent with the runs and scorings they start, a judge's
calls included, from the next one on; a run under way keeps the key it began with. Without it, the home page doesn't
offer their models and a run at them is refused. A person deactivated loses their keys.

A World's engines are in `engines.toml`, which `chatddx import-engine` writes whole, and `remote-engines.toml`, written
by hand.

A World may hold a `synthetic.toml` with a `seed`, which draws scores for every case and configuration none of a
person's runs scored, for the review page to show how a case fares among others before thousands of runs are made
(`src/chatddx/inventory/synthetic.py:drawn`). It loads only while every endpoint is on this machine, so that no World
running real models shows drawn scores (`src/chatddx/inventory/world.py:_synthetic`); the sample World holds one.

A source is sensitive unless it says otherwise, and a directory source reads its vignettes from disk
(`src/chatddx/inventory/sources.py:DirectorySource.fetch`). An endpoint not :Cleared for a sensitive source is refused
its cases (docs/parts/clearance.md, "Vetted endpoints").

# `worker`

Written by `chatddx-dev index` from `[parts.worker]`'s code in `settings.toml`, an entry for each public name, sorted alphabetically whatever its case, so that a class's members follow it, a language's after another's:

Python:

```
## `<name>` `@<decorator>` `[<type parameters>]` `(<bases>)`
`<file>:<qualified name>`

* `<parameter or field>: <type> = <default>`
* ∟`<return type>`

Raises:
1. `<exception>`: `<arguments>` (from `<exception caught>`, through `<private helper>`, in a `ValidationError`)

Finds:
1. `<code>`: `<message>` (`<level>`, from `<exception caught>`, through `<private helper>`)
```

- A constant or a type alias is its definition instead of bullets; a class and its `__init__` leave out ∟, and a method its instance; `*`: the parameters after it are keyword-only, `/`: those before it positional-only.
- Raises and Finds are the function's own and its private helpers', in the order the code reaches them, each once, a `Whoops` left out; what a public function it calls raises is in that function's entry.
- Text is quoted, a value in it as `{<expression>}`, and an argument that isn't text is as written; a finding is a warning unless it gives its level.

- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `EVERY`
`src/chatddx/worker/publish.py:EVERY`

`EVERY = 0.1`

## `LEFT`
`src/chatddx/worker/worker.py:LEFT`

`LEFT = "its worker stopped"`

## `publish.log`
`src/chatddx/worker/publish.py:log`

`log = logging.getLogger(__name__)`

## `worker.log`
`src/chatddx/worker/worker.py:log`

`log = logging.getLogger(__name__)`

## `Publisher`
`src/chatddx/worker/publish.py:Publisher`

## `Publisher.__init__`
`src/chatddx/worker/publish.py:Publisher.__init__`

* `conn: Connection`
* `run: UUID`

## `Publisher.close`
`src/chatddx/worker/publish.py:Publisher.close`

* ∟`None`

## `Publisher.put`
`src/chatddx/worker/publish.py:Publisher.put`

* `said: Named`
* ∟`None`

## `Publisher.run_event`
`src/chatddx/worker/publish.py:Publisher.run_event`

* `event: RunEvent`
* ∟`None`

## `Publisher.scoring_event`
`src/chatddx/worker/publish.py:Publisher.scoring_event`

* `event: ScoringEvent`
* ∟`None`

## `Worker`
`src/chatddx/worker/worker.py:Worker`

* `id: UUID`

## `Worker.__init__`
`src/chatddx/worker/worker.py:Worker.__init__`

* `conninfo: str`
* `inventory: Inventory`
* `beat: timedelta = settings.WORKER_BEAT`
* `lost: timedelta = settings.WORKER_LOST`
* `deadline: timedelta = settings.WORKER_DEADLINE`
* `jobs: int = settings.WORKER_JOBS`
* `online: Online | None = None`

## `Worker.cut`
`src/chatddx/worker/worker.py:Worker.cut`

Stops serving as `stopping` does with its deadline already past: what is under
way is hung up at once and queued again.

* ∟`None`

## `Worker.serve`
`src/chatddx/worker/worker.py:Worker.serve`

* `stopping: threading.Event`
* ∟`None`

## `Worker.wake`
`src/chatddx/worker/worker.py:Worker.wake`

* ∟`None`

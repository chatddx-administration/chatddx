# `curation`

Written by `chatddx-dev index` from `[parts.curation]`'s code in `settings.toml`, an entry for each public name, sorted alphabetically whatever its case, so that a class's members follow it, a language's after another's:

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

## `Appended` `(_Model)`
`src/chatddx/curation/export.py:Appended`

* `thread: int`
* `case: str`
* `name: str`
* `text: str`

## `ARCHIVE`
`src/chatddx/curation/write.py:ARCHIVE`

`ARCHIVE = "archive"`

## `collect`
`src/chatddx/curation/export.py:collect`

What the person holds of the archive's cases: their live expectations under the
archive's expectation schema of a case of the archive's family's current vignette,
each with its fork's base, and their live appendices' heads and cases with
appendices on those vignettes. Writes nothing. Reads every catalog row the person
and the archive are in, each of the person's expectations' divergence, and the
cases bound to the archive's vignettes; all in one transaction.

* `conn: Connection`
* `user: Person`
* ∟`Holding`

Raises:
1. `ValueError`: `"{ARCHIVE!r} is what is exported into; it isn't exported"`
2. `ValueError`: `"no {ARCHIVE!r} yet; sync-archive loads it"`
3. `ValueError`: `"the archive holds {len(schemas)} expectation schemas, not one"`

## `DataCase` `@dataclass(frozen=True)`
`src/chatddx/curation/plan.py:DataCase`

* `tags: tuple[str, ...]`
* `language: str`
* `targets: JsonValue`
* `appendices: Mapping[str, str] = field(default_factory=dict[str, str])`
* `ordered: tuple[Ordered, ...] = ()`

## `FORMAT`
`src/chatddx/curation/export.py:FORMAT`

`FORMAT = 1`

## `Held` `(_Model)`
`src/chatddx/curation/export.py:Held`

* `thread: int`
* `digest: str`
* `case: str`
* `appendices: tuple[str, ...]`
* `forked: bool`
* `base: JsonValue = None`
* `data: JsonValue`

## `Holding` `(_Model)`
`src/chatddx/curation/export.py:Holding`

What a person holds of the archive's cases, as an export reads it from the
store and merges it into a data set: each of their expectations by the archive
case's id with the appendices its case sends, by digest, its fork's base if any;
their appendices by digest; their cases with appendices; and what was left out.
`chatddx export-data --json` prints it and `--from` reads it, so that it can be
read where the store is and merged where the data set is.

* `version: Literal[1] = FORMAT`
* `login: str`
* `vignettes: dict[str, Vignette]`
* `appendices: dict[str, Appended]`
* `expectations: tuple[Held, ...]`
* `cases: tuple[tuple[str, tuple[str, ...]], ...]`
* `said: tuple[str, ...]`

## `load_cases`
`src/chatddx/curation/plan.py:load_cases`

* `data: Path`
* ∟`dict[str, DataCase]`

Raises:
1. `ValueError`: `"{path}: cases are kept in cases-<language>.toml files"`
2. `ValueError`: `"{path}: {e}"` (from `ValueError`)
3. `ValueError`: `"{path}: a cases file has only 'case' tables"`
4. `ValueError`: `"{path}: case.{id} is in {where[id].name} too"`
5. `ValueError`: `"{path}: case.{id}: unknown keys {sorted(stray)}"`
6. `ValueError`: `"{where}: appendices are a table of texts by name"` (through `_appendices`)
7. `ValueError`: `"{where}: appendices {bad} aren't texts"` (through `_appendices`)
8. `ValueError`: `"{where}: a case with appendices is a table"` (through `_ordered`)
9. `ValueError`: `"{where}: unknown keys {sorted(stray)}"` (through `_ordered`)
10. `ValueError`: `"{where}: name its appendices, in order"` (through `_ordered`)
11. `ValueError`: `"{where}: no appendices {unknown}"` (through `_ordered`)
12. `ValueError`: `"{where}: an appendix is named twice"` (through `_ordered`)
13. `ValueError`: `"{path}: case.{id}: a case with appendices is twice"`

## `merge`
`src/chatddx/curation/export.py:merge`

Write the holding into the data set's cases files: each expectation merged
onto the data's by what changed since its fork's base (whole where it is no fork),
the person's value taken where both changed, with the appendices and cases with
appendices it needs; `only` narrows it to those cases. Rewrites only the cases it
changes, each case's tables as one, once they read back as merged and load; with
`dry`, writes nothing. Reads the data set's cases files, and no store.

* `holding: Holding`
* `data: Path`
* `only: Collection[str] = ()`
* `dry: bool = False`
* ∟`list[str]`

Raises:
1. `ValueError`: `"no case {', '.join(unknown)} in {data}"`
2. `ValueError`: `"the archive holds no case {', '.join(missing)}; sync-archive loads it"`
3. `ValueError`: `"{case.path}: {e}"` (from `ValueError`, through `_written`)
4. `AssertionError`: `"{path} would read as other than what was merged"` (through `_written`)

## `merged`
`src/chatddx/curation/export.py:merged`

* `base: _Held`
* `ours: _Held`
* `theirs: _Held`
* `path: str`
* `clashes: list[str]`
* ∟`_Held`

## `Ordered` `@dataclass(frozen=True)`
`src/chatddx/curation/plan.py:Ordered`

* `appendices: tuple[str, ...]`
* `targets: JsonValue = None`

## `Plan` `@dataclass`
`src/chatddx/curation/plan.py:Plan`

* `registry: Registry`
* `facts: Facts`
* `stanzas: list[Planned] = field(default_factory=list)`
* `skipped: list[str] = field(default_factory=list)`
* `unplanned: set[str] = field(default_factory=set[str])`
* `untranslated: list[str] = field(default_factory=list)`
* `compilations: list[str] = field(default_factory=list)`
* `engines: dict[str, str] = field(default_factory=dict)`

## `Plan.named`
`src/chatddx/curation/plan.py:Plan.named`

* `table: str`
* `name: str`
* ∟`Planned`

Raises:
1. `LookupError`: `"no {table} named {name!r} in the plan"`

## `plan_factors`
`src/chatddx/curation/plan.py:plan_factors`

* `data: Path`
* `facts: Facts`
* `compiler: Code`
* `world: World | None = None`
* ∟`Plan`

Raises:
1. `ValueError`: `"{factors}: {', '.join(held)} tables are the World's, in its engines.toml"`
2. `ValueError`: `"{path}: unknown tables {sorted(stray)}"` (through `_stanzas`)
3. `ValueError`: `"{where}: {said}"` (through `_stanzas`)
4. `ValueError`: `"{where}: {e}"` (from `ValueError`, through `_stanzas`)
5. `ValueError`: `"{where} must be a table, not {raw!r}"` (through `_stanzas`)
6. `ValueError`: `"{path}: {table} must be a table, not {stanzas!r}"` (through `_stanzas`)
7. `ValueError`: `"{path}: an engines file holds only {', '.join(_ENGINE_TABLES)} tables, not {', '.join(stray)}"`
8. `ValueError`: `"{path}: {table} {twice} are named before it too"`
9. `ValueError`: `"{factors}: translations are written in the texts-<language>.toml of the language they translate into"`
10. `ValueError`: `"{path}: texts are kept in texts-<language>.toml files"` (through `_texts`)
11. `ValueError`: `"{path}: {e}"` (from `ValueError`, through `_texts`)
12. `ValueError`: `"{table}.{name} is in {where} and texts-{language}.toml: a text is written in one language, and translated into others"`
13. `ValueError`: `"tags must be a list of strings, not {value!r}"` (through `_tags`)
14. `ValueError`: `"recipe.{name}: a recipe's model is the World's: its inventory names the handle configurations are made for"`
15. `ValueError`: `"recipe.{name}: no {part} named {body[part]!r}"`
16. `ValueError`: `"judge.{name}: a judge's model is the World's, which binds the judge to a handle in its inventory's [judge] table"`
17. `ValueError`: `"judge.{name}: no recipe named {recipe!r}"`
18. `ValueError`: `"judge.{name}: {e}"` (from `ValidationError`)
19. `ValueError`: `"judge.{name}: {'; '.join(refused)}"`

## `Planned` `@dataclass(frozen=True)`
`src/chatddx/curation/plan.py:Planned`

* `table: str`
* `name: str`
* `kind: str`
* `digest: str`
* `tags: tuple[str, ...] = ()`
* `description: str | None = None`
* `fork_of: str | None = None`
* `compilation: str | None = None`
* `labels: tuple[str | None, ...] = ()`
* `language: str | None = None`

## `PLANNED_TABLES`
`src/chatddx/curation/plan.py:PLANNED_TABLES`

`PLANNED_TABLES = (*TABLES, "recipe", "judge")`

## `provision`
`src/chatddx/curation/write.py:provision`

Share what the archive holds now with the person, and, with `giftbag`, give
them a fork of each thread of the kinds a person shapes they have none of, live or
deleted, nor, for an expectation, one of their own of its case. Reads every catalog row the archive
and the person are in; all in one transaction.

* `conn: Connection`
* `user: Person`
* `giftbag: bool = True`
* ∟`list[str]`

Raises:
1. `ValueError`: `"{ARCHIVE!r} holds what is provisioned; it isn't provisioned"`
2. `ValueError`: `"no {ARCHIVE!r} yet; sync-archive loads it"`

## `repair`
`src/chatddx/curation/repair.py:repair`

* `conn: Connection`
* `source: DirectorySource`
* `archive: Person`
* `dry: bool = False`
* ∟`list[str]`

## `rewritten`
`src/chatddx/curation/export.py:rewritten`

* `text: str`
* `id: str`
* `table: dict[str, Any]`
* ∟`tuple[str, bool]`

Raises:
1. `ValueError`: `"case.{id}'s tables aren't together"`

## `SHIPPED`
`src/chatddx/curation/plan.py:SHIPPED`

`SHIPPED: dict[str, Mapping[str, Versioned]] = {"tool": TOOLS, "scorer": SCORERS}`

## `short`
`src/chatddx/curation/write.py:short`

* `digest: str`
* ∟`str`

## `sync`
`src/chatddx/curation/write.py:sync`

Write the data set into the archive, the threads and families it holds made
or updated to it, what the archive holds of an earlier one pruned (deleted and
unshared), and what it holds now shared with each person it is already shared
with. Reads every vignette at the source to fingerprint it, and every catalog row
the archive is in; all in one transaction.

* `conn: Connection`
* `plan: Plan`
* `cases: dict[str, DataCase]`
* `source: DirectorySource`
* ∟`list[str]`

Raises:
1. `ValueError`: `"a data set needs exactly one expectation schema"`

## `TABLES`
`src/chatddx/curation/plan.py:TABLES`

`TABLES: dict[str, type[Component]] = {…}`

## `TEXT_TABLES`
`src/chatddx/curation/plan.py:TEXT_TABLES`

`TEXT_TABLES = frozenset(…)`

## `wipe`
`src/chatddx/curation/write.py:wipe`

* `conn: Connection`
* `user: Person`
* ∟`list[str]`

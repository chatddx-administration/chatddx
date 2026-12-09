# Whoopses and asserts in `curation`

Written by `chatddx-dev index` from the `raise Whoops` and `assert` statements in `[parts.curation]`'s code in `settings.toml`, its tests left out, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in>`

```
<the statement, as written>
```
````

- A statement in no name is under its file alone, and a `Whoops` is any of its subclasses too.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `src/chatddx/curation/export.py:_Merge.expectation`

```
assert entry is not None
```

## `src/chatddx/curation/plan.py:plan_factors.under`

```
assert inventory is not None
```

## `src/chatddx/curation/write.py:_Init.binds`

```
assert isinstance(held, Appendix)
```

## `src/chatddx/curation/write.py:_Init.case_family`

```
assert isinstance(held, Appendix)
```

## `src/chatddx/curation/write.py:_Init.family_of`

```
assert isinstance(expectation, Expectation)
```

## `src/chatddx/curation/write.py:_Writer._expecting`

```
assert isinstance(head, Expectation)
```

## `src/chatddx/curation/write.py:_Writer.said`

```
assert isinstance(held, Appendix)
```

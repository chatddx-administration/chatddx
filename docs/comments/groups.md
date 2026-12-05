# Comments in `groups`

Written by `chatddx-dev index` from the comments in `[parts.groups]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

<<<<<<< signed
=======
## `src/chatddx/portal/test/test_groups.py:as_bob`

```
# Non-evident: `signed` runs the app's lifespan and its worker, which this one shares.
```

## `src/chatddx/portal/test/test_groups.py:test_the_header_offers_the_person_alone_and_each_group_they_are_in`

```
# pyright: ignore[reportOptionalMemberAccess]
```
>>>>>>> @stamp

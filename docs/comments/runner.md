# Comments in `runner`

Written by `chatddx-dev index` from the comments in `[parts.runner]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `src/chatddx/runner/online.py:Online._asked`

```
# Dependency: a local engine is served under its digest
# (src/chatddx/factors/engine.py:served_model_name).
```

## `src/chatddx/runner/outcome.py:_streamed`

```
# Accommodating for a stream cut short, which ends before its usage, though its choice
# holds the token ids it streamed.
```

## `src/chatddx/runner/rounds.py:converse`

```
# Policy: the round under way is always the last of turns, replaced whole as it
# grows, so an interrupt between two statements finds it as far as it got.
```

## `src/chatddx/runner/rounds.py:Toolbox.run`

```
# noqa: BLE001
```

## `src/chatddx/runner/run.py:_resumed`

```
# Policy: a run the request started and the worker sends is resumed with nothing written
# yet.
```

## `src/chatddx/runner/run.py:Running.send`

```
# Policy: its own halt, so that a worker's failure halts this run's calls and
# not the caller's.
```

## `src/chatddx/runner/test/helpers.py:_GoingAway`

```
# Accommodating for vLLM, which streams over HTTP/1.1 in chunks, and the fake, over
# HTTP/1.0 until it closes: an engine that goes away mid-stream ends the stream either
# way.
```

## `src/chatddx/runner/test/helpers.py:DELAY`

```
# Policy: slow enough that calls sent together overlap: a fake answer is some 40 tokens.
```

## `src/chatddx/runner/test/test_online.py:test_an_endpoint_offline_is_asked_less_often_till_it_serves_again`

```
# pyright: ignore[reportPrivateUsage]
```

```
# pyright: ignore[reportPrivateUsage]
```

```
# pyright: ignore[reportPrivateUsage]
```

## `src/chatddx/runner/test/test_score.py:scoring_of`

```
# Compromise: By weights, so that a judge a test copies finds its original's engine.
```

## `src/chatddx/runner/unread.py:_ENDS`

```
# Policy: what an engine says is sensitive, how it ended included, so only what is known
# here is said of it.
```

<<<<<<< signed
=======
## `src/chatddx/runner/unread.py:contract`

```
# Dependency: as Output.guidance_text writes a schema.
```

>>>>>>> @stamp
## `src/chatddx/runner/wire.py:Stream.__init__`

```
# Policy: a socket of its own on the connection, so that another thread can shut
# it down without racing the response's close for its descriptor.
```

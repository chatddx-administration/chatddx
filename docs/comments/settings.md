# Comments in `settings`

Written by `chatddx-dev index` from the comments in `[parts.settings]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

## `src/chatddx/settings.py:PROBE_EVERY`

```
# Policy: how often, and how long at most, each local endpoint is asked whether it serves
# its engine now (src/chatddx/runner/online.py:Online), so that a model a host swaps out
# is offline within a probe, and online again within PROBE_OFFLINE_EVERY once swapped back.
```

## `src/chatddx/settings.py:PROBE_OFFLINE_EVERY`

```
# Policy: how long at most an endpoint offline waits to be asked again, as each answer it
# doesn't give doubles its wait: a server that is off, as o11n can declare one, is asked
# about every 5 minutes by each process rather than every PROBE_EVERY.
```

## `src/chatddx/settings.py:SERVE_GRACE`

```
# Policy: how long a server stopping waits on its open responses, a run's event stream
# among them, which ends only with the run's job, before it cuts them off.
```

## `src/chatddx/settings.py:WORKER_DEADLINE`

```
# Policy: within the stop timeout of the service that runs the worker, TimeoutStopSec in
# nix/module.nix.
```

## `src/chatddx/settings.py:WORKER_JOBS`

```
# Policy: bounds a worker's threads, and its connections at 1 + 2 per job
# (src/chatddx/worker/worker.py:Worker._work).
```

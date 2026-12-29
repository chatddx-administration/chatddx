import os
from datetime import timedelta
from pathlib import Path

from psycopg.conninfo import make_conninfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def database(admin: bool = False) -> str:
    return make_conninfo(
        host=os.environ["DB_HOST"],
        user=os.environ["DB_ADMIN" if admin else "DB_USER"],
        dbname=os.environ["DB_NAME"],
    )


SESSION_TTL = timedelta(hours=12)

TYPED_TEXT_LIMIT = 20_000
TYPED_PER_DAY = 1_000

RUNS_PER_DAY = 100_000
ITEMS_PER_RUN = 1000

ROWS_PER_PAGE = 100


# Policy: how long a server stopping waits on its open responses, a run's event stream
# among them, which ends only with the run's job, before it cuts them off.
SERVE_GRACE = timedelta(seconds=5)
WORKER_BEAT = timedelta(seconds=1)
WORKER_LOST = timedelta(seconds=10)
# Policy: within the stop timeout of the service that runs the worker, TimeoutStopSec in
# nix/module.nix.
WORKER_DEADLINE = timedelta(seconds=60)
# Policy: how often, and how long at most, each local endpoint is asked whether it serves
# its engine now (src/chatddx/runner/online.py:Online), so that a model a host swaps out
# is offline within a probe, and online again within PROBE_OFFLINE_EVERY once swapped back.
PROBE_EVERY = timedelta(seconds=15)
PROBE_TIMEOUT = timedelta(seconds=3)
# Policy: how long at most an endpoint offline waits to be asked again, as each answer it
# doesn't give doubles its wait: a server that is off, as o11n can declare one, is asked
# about every 5 minutes by each process rather than every PROBE_EVERY.
PROBE_OFFLINE_EVERY = timedelta(minutes=5)
# Policy: bounds a worker's threads, and its connections at 1 + 2 per job
# (src/chatddx/worker/worker.py:Worker._work).
WORKER_JOBS = 8


def host() -> str:
    return os.environ.get("HOST", "localhost:8000")


def revision() -> str | None:
    return os.environ.get("CHATDDX_REVISION") or None


def world() -> Path | None:
    value = os.environ.get("CHATDDX_WORLD")
    return Path(value) if value else None


def portal_assets() -> Path:
    value = os.environ.get("CHATDDX_PORTAL_ASSETS")
    return Path(value) if value else PROJECT_ROOT / "frontend" / "dist"


def chromium() -> Path | None:
    value = os.environ.get("CHATDDX_CHROMIUM")
    return Path(value) if value else None

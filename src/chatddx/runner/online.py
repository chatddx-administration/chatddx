import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from chatddx import settings
from chatddx.factors.base import Resolver
from chatddx.factors.engine import LocalEngine
from chatddx.inventory import Inventory

from .gate import Refused, confirm


class Online:
    """Which of an inventory's local endpoints serve their engine now, as each last
    answered. Remote endpoints aren't asked, nor any before `start`: either is taken to
    be online, for the gate to confirm as a run starts. An endpoint online is asked
    every `every`, one offline after twice as long as the time before, up to
    `offline_every`."""

    def __init__(
        self,
        inventory: Inventory,
        every: timedelta = settings.PROBE_EVERY,
        timeout: timedelta = settings.PROBE_TIMEOUT,
        offline_every: timedelta = settings.PROBE_OFFLINE_EVERY,
    ) -> None:
        self.inventory: Inventory = inventory
        self._every: float = every.total_seconds()
        self._timeout: float = timeout.total_seconds()
        self._offline_every: float = max(offline_every.total_seconds(), self._every)
        self._guard: threading.Lock = threading.Lock()
        self._local: tuple[str, ...] = ()
        self._offline: dict[str, str] = {}
        self._waits: dict[str, float] = {}
        self._due: dict[str, float] = {}
        self._changed: list[Callable[[], None]] = []
        self._stopping: threading.Event = threading.Event()
        self._probing: threading.Thread | None = None

    def offline(self, endpoint: str) -> str | None:
        """Why the endpoint didn't serve its engine when last asked, or None."""
        with self._guard:
            return self._offline.get(endpoint)

    def on_change(self, changed: Callable[[], None]) -> None:
        with self._guard:
            self._changed.append(changed)

    def start(self, get: Resolver) -> None:
        """Asks each local endpoint at once, resolving its engine with `get`, then again
        every `every` on a thread of its own, till `stop`."""
        with self._guard:
            if self._probing is not None:
                return
            self._local = tuple(
                name
                for name, spec in sorted(self.inventory.endpoints.items())
                if isinstance(get(spec.engine), LocalEngine)
            )
        self.probe()
        probing = threading.Thread(
            target=self._serve, name="chatddx-online", daemon=True
        )
        with self._guard:
            self._probing = probing
        probing.start()

    def stop(self) -> None:
        self._stopping.set()
        with self._guard:
            probing = self._probing
        if probing is not None:
            probing.join()

    def probe(self) -> None:
        """Asks each local endpoint whether it serves its engine, all at once. Costs a
        request to each, of `timeout` at most."""
        with self._guard:
            local = self._local
        self._ask(local, time.monotonic())

    def tick(self, now: float) -> None:
        """Asks, all at once, the local endpoints whose time to be asked again has come
        by `now`, on the clock of `time.monotonic`. Costs a request to each, of `timeout`
        at most."""
        with self._guard:
            due = tuple(n for n in self._local if self._due.get(n, now) <= now)
        self._ask(due, now)

    def _ask(self, endpoints: Sequence[str], now: float) -> None:
        if not endpoints:
            return
        with ThreadPoolExecutor(len(endpoints), "chatddx-probe") as pool:
            found = dict(zip(endpoints, pool.map(self._asked, endpoints), strict=True))
        with self._guard:
            offline = {n: why for n, why in self._offline.items() if n not in found}
            offline |= {n: why for n, why in found.items() if why is not None}
            for name, why in found.items():
                wait = self._every
                if why is not None:
                    wait = min(2 * self._waits.get(name, wait), self._offline_every)
                self._waits[name] = wait
                self._due[name] = now + wait
            changed = offline != self._offline
            self._offline = offline
            told = list(self._changed) if changed else []
        for tell in told:
            tell()

    def _asked(self, endpoint: str) -> str | None:
        # Dependency: a local engine is served under its digest
        # (src/chatddx/factors/engine.py:served_model_name).
        expected = self.inventory.endpoint(endpoint).engine
        try:
            _ = confirm(self.inventory, endpoint, expected, self._timeout)
        except (Refused, ValueError) as e:
            return str(e) or type(e).__name__
        return None

    def _serve(self) -> None:
        while not self._stopping.wait(self._every):
            self.tick(time.monotonic())

import threading
from collections.abc import Callable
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
    be online, for the gate to confirm as a run starts."""

    def __init__(
        self,
        inventory: Inventory,
        every: timedelta = settings.PROBE_EVERY,
        timeout: timedelta = settings.PROBE_TIMEOUT,
    ) -> None:
        self.inventory: Inventory = inventory
        self._every: float = every.total_seconds()
        self._timeout: float = timeout.total_seconds()
        self._guard: threading.Lock = threading.Lock()
        self._local: tuple[str, ...] = ()
        self._offline: dict[str, str] = {}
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
        if not local:
            return
        with ThreadPoolExecutor(len(local), "chatddx-probe") as pool:
            found = dict(zip(local, pool.map(self._asked, local), strict=True))
        offline = {name: why for name, why in found.items() if why is not None}
        with self._guard:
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
            self.probe()

import atexit
import socket
import threading
from collections.abc import Iterator
from contextlib import suppress

# Non-evident: below what Linux and macOS hand out by themselves (from 32768 and 49152 on),
# so that no connection takes a port between its being given and its being listened at;
# above the ports the Worlds name.
FIRST, END, SIZE = 13_000, 32_000, 500


# Non-evident: a block's first port is bound for as long as the process lives, which tells
# other processes testing that the block is taken.
class _Ports:
    def __init__(self) -> None:
        self._guard: threading.Lock = threading.Lock()
        self._lease: socket.socket | None = None
        self._next: Iterator[int] = iter(())
        self._block: range = range(0)

    def give(self, n: int) -> list[int]:
        with self._guard:
            if self._lease is None:
                self._lease, self._block = _leased()
                _ = atexit.register(self._lease.close)
            given: list[int] = []
            for _ in range(2 * len(self._block)):
                if len(given) == n:
                    return given
                port = next(self._next, None)
                if port is None:
                    self._next = iter(self._block)
                elif port not in given and _free(port):
                    given.append(port)
        raise OSError(f"fewer than {n} free ports in {self._block}")


def _leased() -> tuple[socket.socket, range]:
    for first in range(FIRST, END, SIZE):
        lease = socket.socket()
        try:
            lease.bind(("127.0.0.1", first))
        except OSError:
            lease.close()
            continue
        return lease, range(first + 1, first + SIZE)
    raise OSError(f"every block of ports from {FIRST} to {END} is taken")


def _free(port: int) -> bool:
    with socket.socket() as s:
        # Accommodating for connections just closed, past which a server binds likewise.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with suppress(OSError):
            s.bind(("127.0.0.1", port))
            return True
    return False


_PORTS = _Ports()


def free_ports(n: int) -> list[int]:
    """Ports to listen at that no other test is given, in this process or another, till
    this one has given its block's 499."""
    return _PORTS.give(n)

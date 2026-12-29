import socket
import subprocess
import sys

from chatddx.test.ports import FIRST, SIZE, free_ports


def test_a_port_given_isn_t_given_again_nor_one_in_use() -> None:
    first, taken = free_ports(2)
    with socket.socket() as s:
        s.bind(("127.0.0.1", taken))
        s.listen()
        given = [p for _ in range(SIZE // 5) for p in free_ports(5)]
    assert taken not in given
    assert first not in given[: SIZE // 2]


def test_two_processes_are_given_ports_of_blocks_of_their_own() -> None:
    asked = "from chatddx.test.ports import free_ports; print(free_ports(1)[0])"
    said = subprocess.run(
        [sys.executable, "-c", asked], capture_output=True, text=True, check=True
    )
    [ours] = free_ports(1)
    assert (int(said.stdout) - FIRST) // SIZE != (ours - FIRST) // SIZE

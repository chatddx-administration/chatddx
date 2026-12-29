import threading
from datetime import timedelta

from chatddx.curation import Plan
from chatddx.inventory import Inventory
from chatddx.runner import Online
from chatddx.test.world import GPT_OSS, MISTRAL, QWEN, QWEN_BARE, REMOTE, faked


def test_a_local_endpoint_is_offline_till_it_serves_its_engine(
    inventory: Inventory, plan: Plan
) -> None:
    online = Online(inventory, timedelta(hours=1), timedelta(seconds=1))
    assert online.offline(QWEN) is None
    told = threading.Event()
    online.on_change(told.set)
    with faked(inventory, plan.registry.get, QWEN):
        online.start(plan.registry.get)
        assert online.offline(QWEN) is None
        assert told.is_set()
        for endpoint in (QWEN_BARE, GPT_OSS, MISTRAL):
            assert f"endpoint '{endpoint}' can't be confirmed" in (
                online.offline(endpoint) or ""
            )
        assert online.offline(REMOTE) is None
        told.clear()
        online.probe()
        assert not told.is_set()
    with faked(inventory, plan.registry.get, MISTRAL):
        online.probe()
        assert told.is_set()
        assert online.offline(MISTRAL) is None
        assert online.offline(QWEN) is not None
    online.stop()


def test_an_endpoint_offline_is_asked_less_often_till_it_serves_again(
    inventory: Inventory, plan: Plan
) -> None:
    online = Online(
        inventory, timedelta(seconds=15), timedelta(seconds=1), timedelta(seconds=60)
    )
    asked: list[str] = []
    ask = online._asked  # pyright: ignore[reportPrivateUsage]

    def counted(endpoint: str) -> str | None:
        asked.append(endpoint)
        return ask(endpoint)

    online._asked = counted  # pyright: ignore[reportPrivateUsage]

    def ticks(start: float, seconds: range) -> list[int]:
        """The seconds after `start`, ticked each in turn, at which MISTRAL was asked."""
        at: list[int] = []
        for second in seconds:
            asked.clear()
            online.tick(start + second)
            if MISTRAL in asked:
                at.append(second)
        return at

    with faked(inventory, plan.registry.get, QWEN):
        online.start(plan.registry.get)
        online.stop()
        start = online._due[QWEN] - 15  # pyright: ignore[reportPrivateUsage]
        assert online.offline(MISTRAL) is not None
        assert ticks(start, range(15, 225, 15)) == [30, 90, 150, 210]
    with faked(inventory, plan.registry.get, MISTRAL):
        assert ticks(start, range(225, 300, 15)) == [270, 285]
        assert online.offline(MISTRAL) is None

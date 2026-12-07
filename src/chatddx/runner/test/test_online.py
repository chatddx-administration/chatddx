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

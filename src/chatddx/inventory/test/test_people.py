from pathlib import Path

import pytest
from pydantic import ValidationError

from chatddx.inventory import Inventory

ENDPOINT = """
[endpoint.{name}]
engine = "sha256:{digit}"
url = "https://api.example.com/v1/"
{more}
"""


def written(path: Path, more: str) -> Inventory:
    _ = path.write_text(
        '[source.test]\npath = "vignettes"\n'
        + ENDPOINT.format(name="open", digit="c" * 64, more="")
        + ENDPOINT.format(name="closed", digit="d" * 64, more=more)
        + '[cleared]\nopen = ["test"]\nclosed = ["test"]\n'
    )
    return Inventory.load(path)


def test_an_endpoint_naming_people_is_in_theirs_alone(tmp_path: Path) -> None:
    inventory = written(tmp_path / "inventory.toml", 'people = ["olof"]')
    assert inventory.open_to("olof") == inventory
    others = inventory.open_to("bob")
    assert (set(others.endpoints), set(others.cleared)) == ({"open"}, {"open"})
    assert others.sources == inventory.sources


def test_an_endpoint_open_to_nobody_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="people"):
        _ = written(tmp_path / "inventory.toml", "people = []")

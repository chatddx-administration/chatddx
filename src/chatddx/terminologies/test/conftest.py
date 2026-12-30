from pathlib import Path

import pytest

from chatddx.terminologies import Terminology, fake_snomed, snomed


@pytest.fixture
def terminology(tmp_path: Path) -> Terminology:
    return snomed.read(fake_snomed.write(tmp_path))

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))


@pytest.fixture(scope="session")
def spark():
    from shopper_events.session import local_spark
    session = local_spark("tests")
    yield session
    session.stop()

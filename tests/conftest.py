import pytest
from lab.safety import offline_lab
from lab.fixtures import seed

@pytest.fixture(autouse=True)
def local_only():
    with offline_lab() as session:
        yield session

@pytest.fixture
def infrastructure(local_only):
    return local_only, seed(local_only)

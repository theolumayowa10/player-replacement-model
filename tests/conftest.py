import pytest

from scout import config as C


@pytest.fixture(scope="session")
def eng():
    if not (C.DATA / "engine.joblib").exists():
        pytest.skip("run `python -m scout build` first")
    from scout.engine import Engine

    return Engine.load()


@pytest.fixture(scope="session")
def table():
    if not (C.DATA / "players.pkl").exists():
        pytest.skip("run `python -m scout build` first")
    from scout import data

    return data.load()

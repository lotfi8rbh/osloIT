import pytest

from bikerebalancer import db


@pytest.fixture
def engine(tmp_path):
    return db.get_engine(f"sqlite:///{tmp_path / 'test.db'}")

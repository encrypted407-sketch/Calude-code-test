from pathlib import Path

import pytest

from spendwise.config import load_config
from spendwise.db import connect

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "config.yaml").write_text((ROOT / "config.example.yaml").read_text())
    return tmp_path


@pytest.fixture
def cfg(home: Path):
    return load_config(home)


@pytest.fixture
def conn(cfg):
    c = connect(cfg.db_path)
    yield c
    c.close()

"""Общие фикстуры тестов HEP 0.0."""
from datetime import datetime

import pytest

from hep import clock, store
from hep.config import Config


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """Конфиг с каталогом данных во временной папке; HEP_DATA выставлен в окружении."""
    monkeypatch.setenv("HEP_DATA", str(tmp_path))
    return Config(data_dir=tmp_path, dispatchers=("disp",), principal_tg=None)


@pytest.fixture
def frozen_clock():
    """Часы заморожены на 2026-11-13 09:00 UTC; после теста размораживаются."""
    clock.freeze(datetime(2026, 11, 13, 9, 0, tzinfo=clock.UTC))
    try:
        yield clock
    finally:
        clock.freeze(None)


@pytest.fixture
def conn(cfg):
    """Соединение с базой (store.connect появится в T02; до этого тест пропускается)."""
    try:
        c = store.connect(cfg.db_path)
    except NotImplementedError:
        pytest.skip("store.connect ещё не реализован (T02)")
    try:
        yield c
    finally:
        c.close()

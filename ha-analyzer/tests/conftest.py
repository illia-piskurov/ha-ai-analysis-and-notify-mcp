import os
import tempfile
import uuid
from pathlib import Path

# ВАЖЛИВО: env-змінні мають бути виставлені ДО першого імпорту ha_analyzer.* —
# db.py читає HA_ANALYZER_DB на рівні модуля при імпорті.
_TEST_DB_PATH = Path(tempfile.gettempdir()) / f"ha_analyzer_test_{uuid.uuid4().hex}.db"
_TEST_CHROMA_PATH = Path(tempfile.gettempdir()) / f"ha_analyzer_test_chroma_{uuid.uuid4().hex}"
os.environ["HA_ANALYZER_DB"] = str(_TEST_DB_PATH)
os.environ["CHROMA_DB_PATH"] = str(_TEST_CHROMA_PATH)
os.environ["MOCK_HA"] = "true"
os.environ.setdefault("OPENAI_COMPATIBLE_API_KEY", "test-key")

import pytest  # noqa: E402

from ha_analyzer.db import Base, engine, init_db  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_db():
    Base.metadata.drop_all(engine)
    init_db()
    yield


def pytest_sessionfinish(session, exitstatus):
    import shutil

    engine.dispose()
    if _TEST_DB_PATH.exists():
        _TEST_DB_PATH.unlink()
    if _TEST_CHROMA_PATH.exists():
        shutil.rmtree(_TEST_CHROMA_PATH, ignore_errors=True)

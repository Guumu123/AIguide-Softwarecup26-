from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest


TEST_ROOT = Path(tempfile.mkdtemp(prefix="scenic-guide-tests-"))
os.environ["GUIDE_DB_PATH"] = ":memory:"
os.environ["LOCAL_KNOWLEDGE_DIR"] = str(TEST_ROOT / "knowledge")
os.environ["DIFY_API_KEY"] = ""
os.environ["DIFY_DATASET_ID"] = ""


@pytest.fixture(autouse=True)
def clean_store():
    from app.services.store import store

    store.reset_for_tests()
    yield

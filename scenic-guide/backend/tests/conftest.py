from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


TEST_ROOT = Path(tempfile.mkdtemp(prefix="scenic-guide-tests-"))
os.environ["GUIDE_DB_PATH"] = ":memory:"
os.environ["LOCAL_KNOWLEDGE_DIR"] = str(TEST_ROOT / "knowledge")
os.environ["DIFY_API_KEY"] = ""
os.environ["DIFY_DATASET_ID"] = ""
# 测试不触发上游预热，避免真实网络调用。
os.environ["OMNI_WARMUP_ENABLED"] = "0"


@pytest.fixture(autouse=True)
def clean_store_with_admin(monkeypatch):
    """重置运行库，并为测试注入一个有效的管理员令牌。

    管理端接口现在需要 Authorization: Bearer <token>；需要验证未登录或
    令牌无效的场景时，测试自己显式传入 Authorization 头覆盖注入值。
    """
    from app.main import app
    from app.services.auth import reset_failure_counters
    from app.services.store import store

    store.reset_for_tests()
    reset_failure_counters()

    client = TestClient(app)
    created = client.post(
        "/api/admin/auth/init",
        json={"username": "tester", "password": "tester12345"},
    )
    assert created.status_code == 200, created.text
    logged = client.post(
        "/api/admin/login",
        json={"username": "tester", "password": "tester12345"},
    )
    assert logged.status_code == 200, logged.text
    token = logged.json()["token"]

    original = TestClient.request

    def request_with_token(self, method, url, **kwargs):
        headers = kwargs.get("headers")
        if isinstance(headers, dict):
            if "Authorization" not in headers:
                kwargs["headers"] = {**headers, "Authorization": f"Bearer {token}"}
        else:
            kwargs["headers"] = {"Authorization": f"Bearer {token}"}
        return original(self, method, url, **kwargs)

    monkeypatch.setattr(TestClient, "request", request_with_token)
    yield token

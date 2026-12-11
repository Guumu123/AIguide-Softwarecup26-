from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def _login(username: str = "tester", password: str = "tester12345") -> str:
    response = client.post("/api/admin/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["token"]


def test_admin_endpoints_require_token() -> None:
    """未携带令牌时管理端接口必须拒绝访问。"""
    response = client.get("/api/admin/overview", headers={"Authorization": ""})
    assert response.status_code == 401
    assert "登录" in response.json()["detail"]


def test_invalid_token_is_rejected() -> None:
    response = client.get("/api/admin/overview", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401


def test_public_endpoints_stay_open() -> None:
    """游客侧接口不受影响。"""
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/avatar/config").status_code == 200


def test_login_returns_token_and_me_resolves_admin() -> None:
    token = _login()
    assert token
    me = client.get("/api/admin/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "tester"
    assert me.json()["role"] == "admin"


def test_wrong_password_is_rejected_and_audited() -> None:
    response = client.post(
        "/api/admin/login",
        json={"username": "tester", "password": "wrong-password"},
    )
    assert response.status_code == 401
    audit = client.get("/api/admin/audit")
    actions = [item["action"] for item in audit.json()["items"]]
    assert "login_failed" in actions


def test_logout_invalidates_the_token() -> None:
    token = _login()
    logout = client.post("/api/admin/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.status_code == 200
    after = client.get("/api/admin/me", headers={"Authorization": f"Bearer {token}"})
    assert after.status_code == 401


def test_audit_records_login_and_admin_actions() -> None:
    _login()
    written = client.post(
        "/api/admin/audit",
        json={"action": "service_start", "target": "backend:8000", "detail": "桌面应用启动"},
    )
    assert written.status_code == 200
    audit = client.get("/api/admin/audit").json()["items"]
    actions = [item["action"] for item in audit]
    assert "login" in actions
    assert "service_start" in actions
    assert any(item["target"] == "backend:8000" for item in audit)


def test_login_username_ignores_letter_case() -> None:
    """账号大小写输错也应登录成功，返回的仍是库里的正式账号名。"""
    response = client.post(
        "/api/admin/login",
        json={"username": "TeStEr", "password": "tester12345"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["username"] == "tester"


def test_case_variant_failures_lock_the_same_account() -> None:
    """换大小写输错密码，锁定的是同一个账号，不会绕开锁定计数。"""
    for _ in range(5):
        response = client.post(
            "/api/admin/login",
            json={"username": "TESTER", "password": "wrong-password"},
        )
        assert response.status_code == 401, response.text
    locked = client.post(
        "/api/admin/login",
        json={"username": "tester", "password": "tester12345"},
    )
    assert locked.status_code == 429, locked.text


def test_init_cannot_run_twice() -> None:
    response = client.post(
        "/api/admin/auth/init",
        json={"username": "second", "password": "second12345"},
    )
    assert response.status_code == 409


def test_auth_status_reports_initialized_state() -> None:
    status = client.get("/api/admin/auth/status")
    assert status.status_code == 200
    assert status.json()["initialized"] is True

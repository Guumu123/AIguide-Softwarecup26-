"""管理员账号、会话令牌与审计日志（演示版实现）。

密码使用标准库 hashlib.scrypt 加盐哈希，会话令牌为随机不透明字符串，
服务端只保存令牌的 SHA-256 哈希。技术文档 04 §1 描述的 JWT + bcrypt
属于生产化目标，本期先用零新增依赖的方式落地同一套准入语义。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request

from app.services.store import store


TOKEN_TTL_SECONDS = 8 * 3600
MAX_FAILED_ATTEMPTS = 5
LOCK_SECONDS = 600
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32

_failures: dict[str, list[float]] = {}
_failure_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """返回 (密码哈希, 盐) 的十六进制字符串。"""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
        maxmem=64 * 1024 * 1024,
    )
    return digest.hex(), salt.hex()


def verify_password(password: str, password_hash: str, salt: str) -> bool:
    """校验密码；哈希算法升级后旧记录会自动校验失败。"""
    try:
        digest, _ = hash_password(password, bytes.fromhex(salt))
    except ValueError:
        return False
    return hmac.compare_digest(digest, password_hash)


def token_hash(token: str) -> str:
    """令牌只以哈希形式落库，数据库泄露时不能直接复用令牌。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def record_audit(
    admin_id: int | None,
    username: str | None,
    action: str,
    target: str | None = None,
    detail: str | None = None,
) -> None:
    """写一条管理端审计记录。"""
    store.record_audit(
        admin_id=admin_id,
        username=username,
        action=action,
        target=target,
        detail=detail,
    )


def initialize_admin(username: str, password: str) -> dict[str, Any]:
    """首次运行创建管理员账号；已有账号时拒绝重复初始化。"""
    username = username.strip()
    if len(username) < 3:
        raise HTTPException(status_code=400, detail="账号至少 3 个字符")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="密码至少 8 个字符")
    if store.admin_count() > 0:
        raise HTTPException(status_code=409, detail="管理员账号已存在")
    password_hash, salt = hash_password(password)
    admin = store.create_admin(
        username=username,
        password_hash=password_hash,
        salt=salt,
    )
    record_audit(admin.get("id"), admin.get("username"), "admin_created", username, None)
    return {"username": admin.get("username"), "role": admin.get("role"), "initialized": True}


def login(username: str, password: str) -> dict[str, Any]:
    """账号密码换令牌；连续失败 5 次后锁定 10 分钟。

    账号按大小写不敏感匹配：管理员把 ABC 误输成 abc 时应当命中同一个账号，
    失败次数也归入该账号的锁定桶，避免换一种大小写就把正常账号绕开。
    """
    typed = username.strip()
    admin = store.get_admin(typed) or store.get_admin_case_insensitive(typed)
    key = (admin["username"] if admin else typed).lower()
    now = time.time()
    with _failure_lock:
        stamps = [item for item in _failures.get(key, []) if now - item < LOCK_SECONDS]
        _failures[key] = stamps
        locked = len(stamps) >= MAX_FAILED_ATTEMPTS
    if locked:
        raise HTTPException(status_code=429, detail="登录失败次数过多，请 10 分钟后再试")

    if not admin or not verify_password(password, admin["password_hash"], admin["salt"]):
        with _failure_lock:
            _failures.setdefault(key, []).append(time.time())
        record_audit(
            admin.get("id") if admin else None,
            admin["username"] if admin else (typed or None),
            "login_failed",
            None,
            "账号或密码错误",
        )
        raise HTTPException(status_code=401, detail="账号或密码错误")

    with _failure_lock:
        _failures.pop(key, None)
    token = secrets.token_urlsafe(32)
    expires_at = _now() + timedelta(seconds=TOKEN_TTL_SECONDS)
    store.create_session(
        token_hash=token_hash(token),
        admin_id=int(admin["id"]),
        expires_at=expires_at.isoformat(timespec="seconds"),
    )
    store.touch_admin_login(int(admin["id"]))
    record_audit(int(admin["id"]), admin["username"], "login", None, None)
    return {
        "token": token,
        "username": admin["username"],
        "role": admin["role"],
        "expires_at": expires_at.isoformat(timespec="seconds"),
    }


def reset_failure_counters() -> None:
    """清空登录失败计数；测试之间互不影响。"""
    with _failure_lock:
        _failures.clear()


def logout(token: str) -> bool:
    """注销令牌并写审计。"""
    digest = token_hash(token)
    session = store.get_session(digest)
    revoked = store.revoke_session(digest)
    if session:
        admin = store.get_admin_by_id(int(session["admin_id"]))
        record_audit(
            int(session["admin_id"]),
            admin["username"] if admin else None,
            "logout",
            None,
            None,
        )
    return revoked


def authenticate(token: str) -> dict[str, Any] | None:
    """校验令牌并返回管理员信息；过期或已注销时返回 None。"""
    if not token:
        return None
    session = store.get_session(token_hash(token))
    if not session or int(session["revoked"]):
        return None
    try:
        expires_at = datetime.fromisoformat(str(session["expires_at"]))
    except ValueError:
        return None
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= _now():
        store.revoke_session(token_hash(token))
        return None
    return store.get_admin_by_id(int(session["admin_id"]))


def token_from_request(request: Request) -> str:
    """从 Authorization: Bearer <token> 中取出令牌。"""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return ""
    return header.split(" ", 1)[1].strip()


async def require_admin(request: Request) -> dict[str, Any]:
    """FastAPI 依赖：管理端接口必须携带有效管理员令牌。"""
    token = token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="需要管理员登录")
    admin = authenticate(token)
    if not admin:
        raise HTTPException(status_code=401, detail="登录状态无效或已过期")
    return admin

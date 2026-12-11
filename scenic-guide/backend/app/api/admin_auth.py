"""管理员登录、会话与审计接口（演示版）。

这些接口本身不需要令牌，其余 /api/admin/* 接口都必须携带
Authorization: Bearer <token>，由 app.services.auth.require_admin 校验。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.services import auth
from app.services.store import store


router = APIRouter(prefix="/admin", tags=["admin-auth"])


class InitRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class AuditRequest(BaseModel):
    action: str = Field(min_length=1, max_length=64)
    target: str | None = Field(default=None, max_length=200)
    detail: str | None = Field(default=None, max_length=500)


@router.get("/auth/status")
def auth_status() -> dict:
    """前端据此判断是显示"创建管理员"还是"登录"表单。"""
    count = store.admin_count()
    return {"initialized": count > 0, "admin_count": count}


@router.post("/auth/init")
def init_admin(payload: InitRequest) -> dict:
    """首次运行创建管理员账号。"""
    return auth.initialize_admin(payload.username, payload.password)


@router.post("/login")
def login(payload: LoginRequest) -> dict:
    """账号密码换会话令牌。"""
    return auth.login(payload.username, payload.password)


@router.post("/logout")
def logout(request: Request) -> dict:
    """注销当前令牌。"""
    token = auth.token_from_request(request)
    auth.logout(token)
    return {"ok": True}


@router.get("/me")
def me(admin: dict = Depends(auth.require_admin)) -> dict:
    """返回当前登录管理员信息。"""
    return {"username": admin["username"], "role": admin["role"]}


@router.post("/audit")
def write_audit(payload: AuditRequest, admin: dict = Depends(auth.require_admin)) -> dict:
    """管理端与桌面应用共用的审计写入入口。"""
    auth.record_audit(
        int(admin["id"]),
        admin["username"],
        payload.action,
        payload.target,
        payload.detail,
    )
    return {"ok": True}


@router.get("/audit")
def list_audit(
    limit: int = Query(default=50, ge=1, le=200),
    admin: dict = Depends(auth.require_admin),
) -> dict:
    """读取最近的审计记录。"""
    return {"items": store.list_audit(limit=limit)}

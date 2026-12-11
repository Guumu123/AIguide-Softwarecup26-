"""AI 景区数字人向导 · 全栈功能测试

覆盖：基础设施、游客端 API、管理端 API、游客分析 8 接口、OpenAI 兼容层、
WebSocket 会话、数字人端到端、前端可达与构建、数据库口径与幂等、回归测试。

用法（需先启动三个业务服务）：
    python scenic-guide/eval/fullstack_test.py
    python scenic-guide/eval/fullstack_test.py --skip-build    # 跳过前端构建（较慢）

报告输出：scenic-guide/eval/reports/fullstack-test-<日期>.json
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "scenic-guide" / "eval"
REPORT_DIR = EVAL_DIR / "reports"
AUDIO_DIR = EVAL_DIR / "p0_audio"
BACKEND_VENV = ROOT / "scenic-guide" / "backend" / ".venv" / "Scripts" / "python.exe"

API = "http://127.0.0.1:8000"
AVATAR = "http://127.0.0.1:12393"
ADMIN = "http://127.0.0.1:5174"
WS = "ws://127.0.0.1:8000/ws/session"
GUIDE_DB = ROOT / "scenic-guide" / "var" / "guide.db"
TEMP_ADMIN_USER = "selftest"
TEMP_ADMIN_PASSWORD = "selftest12345"

results: list[dict[str, Any]] = []
_client = httpx.Client(timeout=60.0)
_admin_token: str | None = None
_admin_reason = "未登录"


def record(group: str, name: str, ok: bool, detail: str = "", data: Any = None, skip: bool = False) -> bool:
    results.append({"group": group, "name": name, "ok": bool(ok), "skipped": bool(skip),
                    "detail": detail, "data": data})
    flag = "SKIP" if skip else ("PASS" if ok else "FAIL")
    print("[%s] %-10s %-38s %s" % (flag, group, name, detail[:90]))
    return bool(ok)


def admin_login() -> str | None:
    """取得管理员令牌。

    优先使用环境变量 SCENIC_ADMIN_USER / SCENIC_ADMIN_PASSWORD；
    没有可用账号时创建一个临时自检账号，检查结束后删除，保证不占用
    桌面应用首次初始化时用的管理员账号。
    """
    global _admin_token, _admin_reason
    user = os.getenv("SCENIC_ADMIN_USER")
    password = os.getenv("SCENIC_ADMIN_PASSWORD")
    if user and password:
        try:
            r = _client.post(f"{API}/api/admin/login", json={"username": user, "password": password})
        except Exception as exc:
            _admin_reason = "环境变量账号登录异常：%r" % (exc,)
            return None
        if r.status_code == 200:
            _admin_token = r.json()["token"]
            _admin_reason = "使用环境变量账号 %s" % user
            return _admin_token
        _admin_reason = "环境变量账号登录失败：HTTP %s" % r.status_code
        return None
    try:
        status = _client.get(f"{API}/api/admin/auth/status").json()
    except Exception as exc:
        _admin_reason = "读取鉴权状态失败：%r" % (exc,)
        return None
    if status.get("initialized"):
        _admin_reason = "已存在管理员账号，请设置 SCENIC_ADMIN_USER/SCENIC_ADMIN_PASSWORD 后重跑管理端检查"
        return None
    try:
        created = _client.post(f"{API}/api/admin/auth/init",
                               json={"username": TEMP_ADMIN_USER, "password": TEMP_ADMIN_PASSWORD})
        if created.status_code != 200:
            _admin_reason = "创建临时管理员失败：HTTP %s" % created.status_code
            return None
        logged = _client.post(f"{API}/api/admin/login",
                              json={"username": TEMP_ADMIN_USER, "password": TEMP_ADMIN_PASSWORD})
        _admin_token = logged.json()["token"]
        _admin_reason = "使用临时自检账号 %s（结束后删除）" % TEMP_ADMIN_USER
    except Exception as exc:
        _admin_reason = "登录异常：%r" % (exc,)
        return None
    return _admin_token


def remove_temp_admin() -> None:
    """删除自检期间创建的临时管理员及其会话，还原首次初始化状态。"""
    try:
        con = sqlite3.connect(GUIDE_DB)
        con.execute("DELETE FROM admin_session WHERE admin_id IN (SELECT id FROM admin_user WHERE username = ?)",
                    (TEMP_ADMIN_USER,))
        con.execute("DELETE FROM admin_user WHERE username = ?", (TEMP_ADMIN_USER,))
        con.commit()
        con.close()
    except Exception as exc:
        print("清理临时管理员失败：%r" % (exc,))


def uid(prefix: str) -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:10])


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


# ---------------------------------------------------------------- 1 基础设施
def test_infra() -> None:
    g = "基础设施"
    for port, label in ((8000, "知识网关 8000"), (12393, "数字人 12393"), (5174, "管理后台 5174")):
        record(g, f"端口监听 {label}", port_open(port), "" if port_open(port) else "未监听")
    try:
        h = _client.get(f"{API}/api/health").json()
        need = ["status", "env", "omni_configured", "dify_configured", "omni_model", "storage",
                "local_documents", "local_turns"]
        miss = [k for k in need if k not in h]
        record(g, "GET /api/health 字段完整", not miss and h["status"] == "ok",
               "omni=%s dify=%s model=%s turns=%s docs=%s" % (
                   h.get("omni_configured"), h.get("dify_configured"), h.get("omni_model"),
                   h.get("local_turns"), h.get("local_documents")), h)
    except Exception as exc:
        record(g, "GET /api/health", False, repr(exc))
    for name, path, expect in (("guide.db", "scenic-guide/var/guide.db", 10),
                                ("tourism-analysis.db", "scenic-guide/var/tourism-analysis.db", 11)):
        p = ROOT / path
        try:
            con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
            tables = [r[0] for r in con.execute(
                "select name from sqlite_master where type='table' and name<>'sqlite_sequence'")]
            con.close()
            record(g, f"数据库 {name} 可读", len(tables) == expect,
                   "%d 张业务表（期望 %d）" % (len(tables), expect), tables)
            if name == "guide.db":
                admin_tables = {"admin_user", "admin_session", "admin_audit_log"}
                record(g, "guide.db 含管理端账号/会话/审计三表",
                       admin_tables.issubset(set(tables)),
                       "缺少=%s" % (sorted(admin_tables - set(tables)) or "无"), sorted(tables))
        except Exception as exc:
            record(g, f"数据库 {name} 可读", False, repr(exc))


# ------------------------------------------------------------- 2 游客端 API
def test_guest_api() -> None:
    g = "游客端API"
    sid, tid = uid("fs-chat"), uid("fs-turn")
    try:
        t0 = time.perf_counter()
        r = _client.post(f"{API}/api/chat", json={
            "session_id": sid, "turn_id": tid, "text": "灵山大佛有多高？", "scenic_area": "灵山胜境"})
        el = (time.perf_counter() - t0) * 1000
        d = r.json()
        ok = (r.status_code == 200 and d.get("answer") and d.get("citations")
              and "88" in d["answer"] and d.get("retrieval_source") in ("dify", "local", "none"))
        record(g, "POST /api/chat 事实问答", ok,
               "%.0fms source=%s answer=%s" % (el, d.get("retrieval_source"), str(d.get("answer"))[:40]),
               {"elapsed_ms": round(el), "source": d.get("retrieval_source"), "answer": d.get("answer"),
                "citations": len(d.get("citations") or []), "model": d.get("model")})
    except Exception as exc:
        record(g, "POST /api/chat 事实问答", False, repr(exc))
    try:
        r = _client.post(f"{API}/api/chat", json={"session_id": uid("bad"), "turn_id": uid("bad"), "text": ""})
        record(g, "POST /api/chat 空文本被拒", r.status_code == 422, "HTTP %s" % r.status_code)
    except Exception as exc:
        record(g, "POST /api/chat 空文本被拒", False, repr(exc))
    try:
        r = _client.post(f"{API}/api/chat", json={"session_id": uid("bad"), "turn_id": uid("bad"), "text": "灵" * 2500})
        record(g, "POST /api/chat 超长文本被拒", r.status_code == 422, "HTTP %s" % r.status_code)
    except Exception as exc:
        record(g, "POST /api/chat 超长文本被拒", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/avatar/config").json()
        record(g, "GET /api/avatar/config", bool(d.get("skin_id")) and bool(d.get("name")),
               "skin=%s voice=%s published=%s" % (d.get("skin_id"), d.get("voice_id"), d.get("published")), d)
    except Exception as exc:
        record(g, "GET /api/avatar/config", False, repr(exc))
    # 路线
    try:
        r = _client.post(f"{API}/api/routes/recommend", json={
            "session_id": uid("fs-route"), "interests": ["历史文化"],
            "available_minutes": 180, "companions": "elderly"})
        d = r.json()
        ok = r.status_code == 200 and d.get("route_id") and d.get("route")
        record(g, "POST /api/routes/recommend 生成路线", ok,
               "route_id=%s 景点数=%s 总时长=%s 节奏=%s" % (
                   d.get("route_id"), len(d.get("route") or []),
                   (d.get("summary") or {}).get("total_minutes"),
                   str((d.get("summary") or {}).get("pace"))[:20]), d)
        rid = d.get("route_id")
    except Exception as exc:
        record(g, "POST /api/routes/recommend 生成路线", False, repr(exc))
        rid = None
    try:
        r = _client.post(f"{API}/api/routes/recommend", json={"available_minutes": 10, "interests": []})
        record(g, "POST /api/routes/recommend 参数越界被拒", r.status_code == 422, "HTTP %s" % r.status_code)
    except Exception as exc:
        record(g, "POST /api/routes/recommend 参数越界被拒", False, repr(exc))
    if rid:
        try:
            r = _client.post(f"{API}/api/routes/{rid}/adopt")
            record(g, "POST /api/routes/{id}/adopt 采纳", r.status_code == 200 and r.json().get("adopted") is True,
                   "HTTP %s" % r.status_code, r.json())
        except Exception as exc:
            record(g, "POST /api/routes/{id}/adopt 采纳", False, repr(exc))
    try:
        r = _client.post(f"{API}/api/routes/999999/adopt")
        record(g, "POST /api/routes/不存在/adopt 返回 404", r.status_code == 404, "HTTP %s" % r.status_code)
    except Exception as exc:
        record(g, "POST /api/routes/不存在/adopt 返回 404", False, repr(exc))


# ------------------------------------------------------------- 3 语音链路
def test_voice() -> None:
    g = "语音链路"
    wavs = sorted(AUDIO_DIR.glob("*.wav"))
    if not wavs:
        record(g, "语音测试样本", False, "p0_audio 目录无 wav")
        return
    wav = wavs[0].read_bytes()
    try:
        t0 = time.perf_counter()
        r = _client.post(f"{API}/api/transcribe", files={"audio": ("q.wav", wav, "audio/wav")})
        el = (time.perf_counter() - t0) * 1000
        d = r.json()
        record(g, "POST /api/transcribe 真实转写", r.status_code == 200 and bool(d.get("text")),
               "%.0fms text=%r model=%s" % (el, str(d.get("text"))[:30], d.get("model")), d)
    except Exception as exc:
        record(g, "POST /api/transcribe 真实转写", False, repr(exc))
    try:
        t0 = time.perf_counter()
        r = _client.post(f"{API}/api/chat/audio",
                         files={"audio": ("q.wav", wav, "audio/wav")},
                         data={"session_id": uid("fs-audio"), "turn_id": uid("fs-aturn")})
        el = (time.perf_counter() - t0) * 1000
        d = r.json()
        ok = (r.status_code == 200 and d.get("answer") and d.get("question")
              and d.get("audio_base64") and d.get("audio_format") == "pcm_s16le")
        record(g, "POST /api/chat/audio 音频问答", ok,
               "%.0fms 转写=%r 音频字节=%d 引用=%d" % (
                   el, str(d.get("question"))[:24], len(d.get("audio_base64") or ""), len(d.get("citations") or [])),
               # 报告只保留音频字节数，避免 base64 撑大 JSON 体积
               {k: v for k, v in d.items() if k != "audio_base64"} | {"audio_bytes": len(d.get("audio_base64") or "")})
    except Exception as exc:
        record(g, "POST /api/chat/audio 音频问答", False, repr(exc))
    # SSE 流式
    try:
        events: list[dict[str, Any]] = []
        first_audio_ms = None
        total_ms = None
        t0 = time.perf_counter()
        with _client.stream("POST", f"{API}/api/chat/audio/stream",
                            files={"audio": ("q.wav", wav, "audio/wav")},
                            data={"session_id": uid("fs-sse"), "turn_id": uid("fs-sturn")},
                            timeout=120.0) as resp:
            ctype = resp.headers.get("content-type", "")
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                ev = json.loads(payload)
                events.append(ev)
                if ev.get("type") == "audio.chunk" and first_audio_ms is None:
                    first_audio_ms = (time.perf_counter() - t0) * 1000
                if ev.get("type") == "done":
                    total_ms = ev.get("total_ms")
        kinds = [e.get("type") for e in events]
        need = {"transcript", "retrieval", "text.delta", "audio.chunk", "done"}
        ok = need.issubset(set(kinds)) and "text/event-stream" in ctype
        record(g, "POST /api/chat/audio/stream SSE 事件", ok,
               "事件=%s 首个音频=%.0fms done.total_ms=%s" % (kinds, first_audio_ms or -1, total_ms),
               {"events": kinds, "first_audio_ms_measured": round(first_audio_ms, 1) if first_audio_ms else None,
                "total_ms": total_ms})
    except Exception as exc:
        record(g, "POST /api/chat/audio/stream SSE 事件", False, repr(exc))


# ------------------------------------------------------------- 4 管理端 API
def test_admin_api() -> None:
    g = "管理端API"
    if not _admin_token:
        record(g, "管理端接口需要管理员令牌", True, _admin_reason, None, skip=True)
        return
    for path, label in (("/api/admin/overview", "数据总览"),
                         ("/api/admin/knowledge", "知识库总览"),
                         ("/api/admin/avatar", "形象配置"),
                         ("/api/admin/avatar/public", "形象配置只读别名"),
                         ("/api/admin/sentiment", "游客感受度"),
                         ("/api/admin/dashboard", "数据大屏"),
                         ("/api/admin/conversations", "对话记录"),
                         ("/api/admin/routes/analytics", "路线效果分析")):
        try:
            r = _client.get(f"{API}{path}")
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            record(g, "GET %s %s" % (path, label), r.status_code == 200,
                   "HTTP %s keys=%s" % (r.status_code, ",".join(list(body)[:6])), None)
        except Exception as exc:
            record(g, "GET %s %s" % (path, label), False, repr(exc))
    # 检索测试
    try:
        r = _client.post(f"{API}/api/admin/knowledge/retrieve", json={"query": "灵山大佛有多高", "top_k": 4})
        d = r.json()
        ok = r.status_code == 200 and d.get("items") and d.get("source") in ("dify", "local", "sample", "none")
        record(g, "POST /api/admin/knowledge/retrieve 检索", ok,
               "source=%s 命中=%d 首条score=%s" % (d.get("source"), len(d.get("items") or []),
                                                (d.get("items") or [{}])[0].get("score")), d)
    except Exception as exc:
        record(g, "POST /api/admin/knowledge/retrieve 检索", False, repr(exc))
    try:
        r = _client.post(f"{API}/api/admin/knowledge/retrieve", json={"query": "x", "top_k": 99})
        record(g, "检索 top_k 越界被拒", r.status_code == 422, "HTTP %s" % r.status_code)
    except Exception as exc:
        record(g, "检索 top_k 越界被拒", False, repr(exc))
    # 上传 -> 列表 -> 删除 闭环
    doc_id = None
    try:
        fname = "%s.md" % uid("fs-upload")
        payload = "# 全栈测试文档\n\n灵山大佛通高 88 米，佛体 79 米。\n".encode("utf-8")
        r = _client.post(f"{API}/api/admin/knowledge/upload",
                         files={"file": (fname, payload, "text/markdown")},
                         data={"doc_type": "测试文档"})
        d = r.json()
        doc_id = (d.get("document") or {}).get("id")
        record(g, "POST 上传文档（本地索引）", r.status_code == 200 and bool(doc_id),
               "doc_id=%s provider=%s warning=%s" % (doc_id, d.get("provider_doc_id"), str(d.get("warning"))[:40]), d)
    except Exception as exc:
        record(g, "POST 上传文档（本地索引）", False, repr(exc))
    if doc_id:
        try:
            lst = _client.get(f"{API}/api/admin/knowledge").json()
            docs = lst.get("documents") or []
            hit = any(d.get("id") == doc_id for d in docs)
            record(g, "上传文档出现在知识库列表", hit, "文档数=%d" % len(docs), None)
        except Exception as exc:
            record(g, "上传文档出现在知识库列表", False, repr(exc))
        try:
            r = _client.delete(f"{API}/api/admin/knowledge/documents/{doc_id}")
            record(g, "DELETE 删除测试文档", r.status_code == 200, "HTTP %s" % r.status_code, r.json())
        except Exception as exc:
            record(g, "DELETE 删除测试文档", False, repr(exc))
        try:
            lst = _client.get(f"{API}/api/admin/knowledge").json()
            gone = not any(d.get("id") == doc_id for d in (lst.get("documents") or []))
            record(g, "删除后文档不再出现在列表", gone, "文档数=%d" % len(lst.get("documents") or []), None)
        except Exception as exc:
            record(g, "删除后文档不再出现在列表", False, repr(exc))
    # FAQ CRUD
    faq_id = None
    try:
        q = "全栈测试问题-%s" % uuid.uuid4().hex[:6]
        r = _client.post(f"{API}/api/admin/knowledge/faqs", json={
            "question": q, "answer": "这是全栈测试写入的临时答案。", "category": "测试",
            "priority": 1, "enabled": True})
        d = r.json()
        faq_id = (d.get("faq") or {}).get("id")
        record(g, "POST 新增 FAQ", r.status_code == 200 and bool(faq_id), "faq_id=%s" % faq_id, d)
    except Exception as exc:
        record(g, "POST 新增 FAQ", False, repr(exc))
    if faq_id:
        try:
            r = _client.put(f"{API}/api/admin/knowledge/faqs/{faq_id}", json={
                "question": (d.get("faq") or {}).get("question", "q"),
                "answer": "这是全栈测试更新后的答案。", "category": "测试", "priority": 2, "enabled": True})
            ok = r.status_code == 200 and "更新后" in (r.json().get("faq") or {}).get("answer", "")
            record(g, "PUT 更新 FAQ", ok, "HTTP %s" % r.status_code, r.json())
        except Exception as exc:
            record(g, "PUT 更新 FAQ", False, repr(exc))
        try:
            r = _client.delete(f"{API}/api/admin/knowledge/faqs/{faq_id}")
            record(g, "DELETE 删除 FAQ", r.status_code == 200, "HTTP %s" % r.status_code, r.json())
        except Exception as exc:
            record(g, "DELETE 删除 FAQ", False, repr(exc))
    # 形象配置：读 -> 写回同值（不改变实际配置）
    try:
        cur = _client.get(f"{API}/api/admin/avatar").json().get("profile") or {}
        payload = {k: cur.get(k) for k in ("name", "skin_id", "model_url", "preview_url", "voice_id",
                                          "voice_speed", "speech_style", "ui_theme", "license_note", "published")}
        payload = {k: v for k, v in payload.items() if v is not None}
        r = _client.put(f"{API}/api/admin/avatar", json=payload)
        record(g, "PUT 形象配置（写回原值）", r.status_code == 200, "HTTP %s skin=%s" % (
            r.status_code, (r.json().get("profile") or {}).get("skin_id")), r.json())
    except Exception as exc:
        record(g, "PUT 形象配置（写回原值）", False, repr(exc))


# --------------------------------------------- 4b 管理端内容级断言（不只校验状态码）
def _nonempty(v: Any) -> bool:
    """判断响应字段是否含真实内容（None 与空容器都视为缺失）。"""
    if v is None:
        return False
    if isinstance(v, (str, list, dict, tuple, set)):
        return len(v) > 0
    return True


def test_admin_content() -> None:
    if not _admin_token:
        record("管理端内容", "管理端接口需要管理员令牌", True, _admin_reason, None, skip=True)
        return
    """校验管理端只读接口返回的业务内容，避免仅凭 HTTP 200 判定通过。"""
    g = "管理端内容"
    try:
        d = _client.get(f"{API}/api/admin/overview").json()
        kpis = d.get("kpis") or []
        record(g, "overview KPI 均为数值", bool(kpis) and all(isinstance(k.get("value"), (int, float)) for k in kpis),
               "kpis=%d 值=%s" % (len(kpis), [k.get("value") for k in kpis]), None)
        for field, label in (("hot_questions", "热门问题"), ("recent_conversations", "最近对话"), ("trend", "服务趋势")):
            record(g, "overview %s 非空" % label, _nonempty(d.get(field)), "n=%d" % len(d.get(field) or []), None)
    except Exception as exc:
        record(g, "overview 内容校验", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/knowledge").json()
        docs = d.get("documents") or []
        record(g, "knowledge 文档字段完整", bool(docs) and all(
            x.get("filename") and x.get("status") and x.get("chunk_count") is not None for x in docs),
            "docs=%d %s" % (len(docs), [x.get("filename") for x in docs]), None)
        record(g, "knowledge FAQ 含命中数", bool(d.get("faqs")) and all(
            isinstance(f.get("hits"), int) for f in d.get("faqs") or []), "faqs=%d" % len(d.get("faqs") or []), None)
        binding = d.get("binding") or {}
        record(g, "knowledge 绑定 Dify 非本地模式",
               binding.get("configured") is True and binding.get("local_mode") is False,
               "source=%s configured=%s local_mode=%s" % (d.get("source"), binding.get("configured"), binding.get("local_mode")), None)
        record(g, "knowledge 无降级告警", not d.get("warning"), "warning=%r" % (d.get("warning"),), None)
    except Exception as exc:
        record(g, "knowledge 内容校验", False, repr(exc))
    try:
        pub = _client.get(f"{API}/api/avatar/config").json()
        full = (_client.get(f"{API}/api/admin/avatar").json().get("profile") or {})
        record(g, "avatar 已发布且公开与内部一致",
               pub.get("published") is True and pub.get("skin_id") == full.get("skin_id")
               and pub.get("voice_id") == full.get("voice_id"),
               "公开=%s/%s 内部=%s/%s" % (pub.get("skin_id"), pub.get("voice_id"), full.get("skin_id"), full.get("voice_id")), None)
        record(g, "avatar 含许可说明", _nonempty(full.get("license_note")),
               "license_note 长度=%d" % len(full.get("license_note") or ""), None)
    except Exception as exc:
        record(g, "avatar 内容校验", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/sentiment").json()
        record(g, "sentiment 样本量为正", isinstance(d.get("sample_size"), int) and d.get("sample_size") > 0,
               "sample_size=%s 区间=%s" % (d.get("sample_size"), d.get("period")), None)
    except Exception as exc:
        record(g, "sentiment 内容校验", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/dashboard").json()
        record(g, "dashboard 小时分布非空", _nonempty(d.get("hourly")), "n=%d" % len(d.get("hourly") or []), None)
        record(g, "dashboard KPI 非空", _nonempty(d.get("kpis")), "n=%d" % len(d.get("kpis") or []), None)
    except Exception as exc:
        record(g, "dashboard 内容校验", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/conversations").json()
        items = d.get("items") or []
        record(g, "conversations total 与条目自洽",
               isinstance(d.get("total"), int) and d.get("total") >= len(items) and len(items) > 0,
               "total=%s items=%d" % (d.get("total"), len(items)), None)
    except Exception as exc:
        record(g, "conversations 内容校验", False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/routes/analytics").json()
        record(g, "routes analytics 汇总非空", bool(d.get("summary")), "summary=%s" % (d.get("summary"),), None)
    except Exception as exc:
        record(g, "routes analytics 内容校验", False, repr(exc))
    try:
        m = _client.get(f"{API}/api/admin/tourism/meta").json()
        o = _client.get(f"{API}/api/admin/tourism/overview").json()
        record(g, "tourism meta 有批次与时间区间", bool(m.get("batch_id")) and bool(m.get("data_period")),
               "batch=%s 区间=%s" % (m.get("batch_id"), m.get("data_period")), None)
        record(g, "tourism overview 记录数为正",
               isinstance(o.get("record_count"), int) and o.get("record_count") > 0,
               "记录=%s 游客=%s" % (o.get("record_count"), o.get("tourist_count")), None)
    except Exception as exc:
        record(g, "tourism 内容校验", False, repr(exc))
    try:
        d = _client.post(f"{API}/api/admin/knowledge/retrieve",
                         json={"query": "灵山大佛有多高", "top_k": 4}).json()
        items = d.get("items") or []
        record(g, "检索命中含事实内容", bool(items) and any("88" in (i.get("content") or "") for i in items),
               "source=%s 命中=%d 首条score=%s" % (d.get("source"), len(items),
                                              (items or [{}])[0].get("score")), None)
    except Exception as exc:
        record(g, "检索内容校验", False, repr(exc))


# ---------------------------------------------------------- 5 游客分析接口
TOURISM = ["/api/admin/tourism/meta", "/api/admin/tourism/overview", "/api/admin/tourism/trends",
           "/api/admin/tourism/attractions", "/api/admin/tourism/spending",
           "/api/admin/tourism/profiles", "/api/admin/tourism/quality",
           "/api/admin/tourism/route-candidates"]


def test_tourism() -> None:
    g = "游客分析"
    if not _admin_token:
        record(g, "游客分析接口需要管理员令牌", True, _admin_reason, None, skip=True)
        return
    for path in TOURISM:
        try:
            r = _client.get(f"{API}{path}", params={"date_from": "2025-01-01", "date_to": "2025-12-31"})
            d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            ok = r.status_code == 200
            if ok and "quality" not in path and "meta" not in path:
                ok = d.get("source") == "tourism_sample_db" and d.get("is_sample") is True
            record(g, "GET %s" % path.replace("/api/admin/tourism", ""), ok,
                   "HTTP %s source=%s is_sample=%s" % (r.status_code, d.get("source"), d.get("is_sample")), None)
        except Exception as exc:
            record(g, "GET %s" % path, False, repr(exc))
    try:
        d = _client.get(f"{API}/api/admin/tourism/overview").json()
        ok = (d.get("record_count") == 140447 and d.get("tourist_count") == 50000
              and d.get("data_period") == "2025-01-01~2025-12-31")
        record(g, "游客数据口径与文档一致", ok,
               "记录=%s 游客=%s 区间=%s 满意度=%s 次均消费=%s" % (
                   d.get("record_count"), d.get("tourist_count"), d.get("data_period"),
                   d.get("avg_satisfaction"), d.get("avg_total_cost")), d)
    except Exception as exc:
        record(g, "游客数据口径与文档一致", False, repr(exc))


# ------------------------------------------------------- 6 OpenAI 兼容层
def test_openai_compat() -> None:
    g = "OpenAI兼容"
    try:
        r = _client.post(f"{API}/v1/chat/completions", json={
            "model": "scenic-guide", "messages": [{"role": "user", "content": "灵山大佛有多高？"}]})
        d = r.json()
        ok = (r.status_code == 200 and d.get("choices")
              and d["choices"][0]["message"].get("content")
              and d.get("usage", {}).get("total_tokens", 0) >= 0)
        record(g, "POST /v1/chat/completions 非流式", ok,
               "model=%s 内容=%s tokens=%s" % (d.get("model"), str(d["choices"][0]["message"].get("content"))[:30]
                                             if d.get("choices") else "", d.get("usage")), d)
    except Exception as exc:
        record(g, "POST /v1/chat/completions 非流式", False, repr(exc))
    try:
        chunks, done = [], False
        with _client.stream("POST", f"{API}/v1/chat/completions", json={
                "model": "scenic-guide", "stream": True,
                "messages": [{"role": "user", "content": "灵山大佛有多高？"}]}, timeout=90.0) as resp:
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        done = True
                        break
                    chunks.append(json.loads(payload))
        text = "".join(c.get("choices", [{}])[0].get("delta", {}).get("content") or "" for c in chunks)
        record(g, "POST /v1/chat/completions 流式", done and len(chunks) > 0 and len(text) > 0,
               "分片=%d [DONE]=%s 文本=%r" % (len(chunks), done, text[:30]), None)
    except Exception as exc:
        record(g, "POST /v1/chat/completions 流式", False, repr(exc))


# --------------------------------------------------------- 7 WebSocket 会话
async def _ws_roundtrip(cancel: bool) -> dict[str, Any]:
    import websockets
    sid, tid = uid("fs-ws"), uid("fs-wturn")
    seen: list[str] = []
    texts: list[str] = []
    async with websockets.connect(WS, open_timeout=15, max_size=8 * 1024 * 1024) as sock:
        await sock.send(json.dumps({"type": "session.start", "session_id": sid, "scenic_area": "灵山胜境"}))
        await sock.send(json.dumps({"type": "user.text", "session_id": sid, "turn_id": tid,
                                     "text": "灵山大佛有多高？"}))
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(sock.recv(), timeout=60)
            except asyncio.TimeoutError:
                break
            ev = json.loads(raw)
            kind = ev.get("type")
            seen.append(kind)
            if kind == "assistant.text.delta":
                texts.append(ev.get("text") or "")
            if cancel and kind == "turn.started":
                await sock.send(json.dumps({"type": "turn.cancel", "session_id": sid,
                                             "turn_id": tid, "reason": "user_barge_in"}))
            if kind in ("turn.done", "turn.cancelled"):
                break
    return {"events": seen, "text": "".join(texts)}


def test_websocket() -> None:
    g = "WebSocket"
    try:
        res = asyncio.run(_ws_roundtrip(cancel=False))
        need = {"session.ready", "turn.started", "assistant.text.delta", "turn.done"}
        got = set(res["events"])
        record(g, "/ws/session 文本轮次事件完整", need.issubset(got) and len(res["text"]) > 0,
               "事件=%s 文本长度=%d" % (res["events"][:6], len(res["text"])), res["events"])
    except Exception as exc:
        record(g, "/ws/session 文本轮次事件完整", False, repr(exc))
    try:
        res = asyncio.run(_ws_roundtrip(cancel=True))
        record(g, "/ws/session 手动打断取消", "turn.cancelled" in res["events"],
               "事件=%s" % res["events"][:6], res["events"])
    except Exception as exc:
        record(g, "/ws/session 手动打断取消", False, repr(exc))


# ------------------------------------------------------- 8 数字人端到端
def test_avatar_e2e() -> None:
    g = "数字人E2E"
    script = str(ROOT / "digital-human" / "scripts" / "smoke_ws.py")
    py = str(ROOT / "digital-human" / ".venv" / "Scripts" / "python.exe")
    if not (ROOT / "digital-human" / ".venv").exists():
        record(g, "数字人 WebSocket 语音文本链路", False, "找不到 digital-human 虚拟环境")
        return
    try:
        p = subprocess.run([py, script, "--text", "灵山大佛有多高？"], capture_output=True,
                           text=True, timeout=120, encoding="utf-8", errors="replace")
        out = (p.stdout or "") + (p.stderr or "")
        got_audio = "recv audio" in out
        got_text = "recv full-text" in out
        record(g, "数字人 WebSocket 文本+音频", p.returncode == 0 and got_audio and got_text,
               "returncode=%s 文本=%s 音频=%s" % (p.returncode, got_text, got_audio), out[-600:])
    except Exception as exc:
        record(g, "数字人 WebSocket 文本+音频", False, repr(exc))


# ------------------------------------------------------------- 9 前端可达
def test_frontend() -> None:
    g = "前端"
    for base, label in ((AVATAR, "数字人页面"), (ADMIN, "管理后台")):
        try:
            r = _client.get(base + "/")
            record(g, "%s %s 可访问" % (base, label), r.status_code == 200,
                   "HTTP %s 长度=%d" % (r.status_code, len(r.content)), None)
        except Exception as exc:
            record(g, "%s %s 可访问" % (base, label), False, repr(exc))
    try:
        html = _client.get(AVATAR + "/").text
        import re as _re
        assets = _re.findall(r'(?:src|href)="([^"]+)"', html)
        bad = []
        for a in assets:
            if a.startswith("http") or a.startswith("data:"):
                continue
            try:
                rr = _client.get(base_join(AVATAR, a))
                if rr.status_code != 200:
                    bad.append("%s=%s" % (a, rr.status_code))
            except Exception as exc:
                bad.append("%s %r" % (a, exc))
        record(g, "数字人前端静态资源全部 200", not bad, "资源=%d 异常=%s" % (len(assets), bad or "无"), assets)
    except Exception as exc:
        record(g, "数字人前端静态资源全部 200", False, repr(exc))
    try:
        html = _client.get(ADMIN + "/").text
        import re as _re
        assets = _re.findall(r'(?:src|href)="([^"]+)"', html)
        bad = []
        for a in assets:
            if a.startswith("http") or a.startswith("data:"):
                continue
            try:
                rr = _client.get(base_join(ADMIN, a))
                if rr.status_code != 200:
                    bad.append("%s=%s" % (a, rr.status_code))
            except Exception as exc:
                bad.append("%s %r" % (a, exc))
        record(g, "管理后台静态资源全部 200", not bad, "资源=%d 异常=%s" % (len(assets), bad or "无"), assets)
    except Exception as exc:
        record(g, "管理后台静态资源全部 200", False, repr(exc))


def base_join(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


# ------------------------------------------------------------- 10 前端构建
def test_build(skip: bool) -> None:
    g = "前端构建"
    if skip:
        record(g, "跳过前端构建", True, "--skip-build")
        return
    for rel, label in (("scenic-guide/admin", "管理后台"), ("scenic-guide/web", "游客端 PWA")):
        wd = ROOT / rel
        if not (wd / "node_modules").exists():
            record(g, "%s npm run build" % label, False, "缺少 node_modules")
            continue
        try:
            p = subprocess.run("npm run build", shell=True, cwd=str(wd), capture_output=True,
                               text=True, timeout=420, encoding="utf-8", errors="replace")
            tail = ((p.stdout or "") + (p.stderr or ""))[-400:]
            record(g, "%s npm run build" % label, p.returncode == 0,
                   "returncode=%s" % p.returncode, tail)
        except Exception as exc:
            record(g, "%s npm run build" % label, False, repr(exc))


# ------------------------------------------------------------- 11 回归与幂等
def test_regression() -> None:
    g = "回归与幂等"
    backend = ROOT / "scenic-guide" / "backend"
    try:
        p = subprocess.run([str(BACKEND_VENV), "-m", "pytest", "-q"], cwd=str(backend),
                           capture_output=True, text=True, timeout=300,
                           encoding="utf-8", errors="replace")
        tail = (p.stdout or "").strip().splitlines()[-1] if (p.stdout or "").strip() else ""
        record(g, "后端 pytest 全量", p.returncode == 0, tail, None)
    except Exception as exc:
        record(g, "后端 pytest 全量", False, repr(exc))
    # 幂等：同一 session_id + turn_id 重复提交，轮次表不应出现重复行
    sid, tid = uid("fs-idem"), uid("fs-iturn")
    try:
        db = ROOT / "scenic-guide" / "var" / "guide.db"
        con = sqlite3.connect(db)
        before = con.execute("select count(*) from conversation_turn where session_id=? and turn_id=?",
                              (sid, tid)).fetchone()[0]
        con.close()
        for _ in range(2):
            _client.post(f"{API}/api/chat", json={"session_id": sid, "turn_id": tid,
                                                  "text": "灵山大佛有多高？", "scenic_area": "灵山胜境"})
        con = sqlite3.connect(db)
        after = con.execute("select count(*) from conversation_turn where session_id=? and turn_id=?",
                             (sid, tid)).fetchone()[0]
        con.close()
        record(g, "重复 turn_id 幂等（不产生重复行）", after == 1,
               "提交2次后行数=%d" % after, None)
    except Exception as exc:
        record(g, "重复 turn_id 幂等（不产生重复行）", False, repr(exc))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-build", action="store_true")
    args = ap.parse_args()

    started = time.time()
    token = admin_login()
    if token:
        _client.headers["Authorization"] = "Bearer %s" % token
    stages = [
        ("基础设施", test_infra),
        ("游客端API", test_guest_api),
        ("语音链路", test_voice),
        ("管理端API", test_admin_api),
        ("管理端内容", test_admin_content),
        ("游客分析", test_tourism),
        ("OpenAI兼容", test_openai_compat),
        ("WebSocket", test_websocket),
        ("数字人E2E", test_avatar_e2e),
        ("前端", test_frontend),
        ("前端构建", lambda: test_build(args.skip_build)),
        ("回归与幂等", test_regression),
    ]
    for label, fn in stages:
        print("\n--- %s ---" % label)
        try:
            fn()
        except Exception as exc:
            record(label, "阶段执行异常", False, repr(exc))

    remove_temp_admin()
    _client.headers.pop("Authorization", None)

    total = len(results)
    passed = sum(1 for r in results if r["ok"] and not r.get("skipped"))
    failed = sum(1 for r in results if not r["ok"])
    skipped = sum(1 for r in results if r.get("skipped"))
    print("\n" + "=" * 78)
    print("全栈测试完成：%d 项，通过 %d，失败 %d，跳过 %d，用时 %.1fs" % (
        total, passed, failed, skipped, time.time() - started))
    for r in results:
        if not r["ok"]:
            print("  FAIL  [%s] %s :: %s" % (r["group"], r["name"], r["detail"]))
        elif r.get("skipped"):
            print("  SKIP  [%s] %s :: %s" % (r["group"], r["name"], r["detail"]))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = REPORT_DIR / ("fullstack-test-%s.json" % stamp)
    out.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_sec": round(time.time() - started, 1),
        "summary": {"total": total, "passed": passed, "failed": failed, "skipped": skipped},
        "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("报告：%s" % out)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

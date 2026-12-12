"""景区导览的本地 SQLite 持久化层。

负责形象配置、会话轮次、路线推荐、知识文档/分块、FAQ 以及管理端账号、
会话与审计的建表与读写，同时提供后台所需的 KPI、感受度、数据大屏和路线效果聚合查询。
PostgreSQL DDL 只是目标生产结构，当前运行库仍以 SQLite 为准。
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from typing import Any, Iterable

from app.config import settings


DEFAULT_AVATAR: dict[str, Any] = {
    "name": "灵山小向导",
    "skin_id": "deepfish",
    "model_url": "/live2d-models/deepfish/deepfish.model3.json",
    "preview_url": None,
    "voice_id": "Tina",
    "voice_speed": 1.0,
    "speech_style": "story",
    "ui_theme": "zen_cyan",
    "license_note": "DeepFish 大肥鱼 · 神宫凉子 · CC BY-NC-SA 4.0；仅课程演示，不可二次分发",
    "published": True,
}

POSITIVE_WORDS = (
    "谢谢",
    "很好",
    "喜欢",
    "精彩",
    "方便",
    "满意",
    "漂亮",
    "震撼",
    "太棒",
    "值得",
)
NEGATIVE_WORDS = (
    "排队",
    "太贵",
    "失望",
    "太累",
    "找不到",
    "不好",
    "差",
    "等太久",
    "投诉",
    "没有",
    "关闭",
)
MAX_EXTRACT_CHARS = 1_000_000
MAX_XLSX_ROWS = 5000
MAX_CHUNKS = 1200


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat(timespec="seconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def infer_emotion(text: str | None) -> tuple[str, float]:
    """用轻量关键词规则估算游客情绪，避免为演示链路额外引入情感模型。"""
    content = text or ""
    positive = sum(content.count(word) for word in POSITIVE_WORDS)
    negative = sum(content.count(word) for word in NEGATIVE_WORDS)
    if positive > negative:
        return "positive", 4.5
    if negative > positive:
        return "negative", 2.0
    return "neutral", 3.5


def _topic(text: str | None) -> str:
    content = text or ""
    rules = (
        (("表演", "场次", "几点", "演出"), "表演场次与时间"),
        (("路线", "老人", "孩子", "半天", "小时", "怎么走"), "路线与体力安排"),
        (("历史", "文化", "佛教", "故事", "由来"), "历史文化讲解"),
        (("门票", "票价", "价格", "开放", "时间"), "票价与开放时间"),
        (("餐饮", "吃饭", "休息", "厕所", "素斋"), "餐饮与休息点"),
    )
    for words, topic in rules:
        if any(word in content for word in words):
            return topic
    return "其他咨询"


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def extract_document_text(filename: str, data: bytes) -> str:
    """从上传文件中提取纯文本；支持 txt/md/csv/json/docx/xlsx。"""
    suffix = Path(filename).suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".json"}:
        return _decode_text(data)[:MAX_EXTRACT_CHARS]
    if suffix == ".docx":
        with zipfile.ZipFile(_bytes_file(data)) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
        from xml.etree import ElementTree

        root = ElementTree.fromstring(xml)
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        lines: list[str] = []
        for paragraph in root.iter(f"{namespace}p"):
            pieces = [
                node.text or ""
                for node in paragraph.iter(f"{namespace}t")
                if node.text
            ]
            line = unescape("".join(pieces)).strip()
            line = re.sub(r"<[^>]+>", "", line).strip()
            if line:
                lines.append(line)
        return "\n".join(lines)[:MAX_EXTRACT_CHARS]
    if suffix == ".xlsx":
        return _extract_xlsx_text(data)[:MAX_EXTRACT_CHARS]
    return ""


def _bytes_file(data: bytes):
    from io import BytesIO

    return BytesIO(data)


def _extract_xlsx_text(data: bytes) -> str:
    with zipfile.ZipFile(_bytes_file(data)) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            xml = archive.read("xl/sharedStrings.xml").decode("utf-8", errors="ignore")
            for item in re.findall(r"<si>.*?</si>", xml, flags=re.S):
                texts = re.findall(r"<t[^>]*>(.*?)</t>", item, flags=re.S)
                shared.append(unescape("".join(texts)))

        rows: list[str] = []
        sheets = sorted(
            name
            for name in archive.namelist()
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        for sheet in sheets[:3]:
            xml = archive.read(sheet).decode("utf-8", errors="ignore")
            for row_xml in re.findall(r"<row[ >].*?</row>", xml, flags=re.S):
                if len(rows) >= MAX_XLSX_ROWS:
                    return "\n".join(rows)
                cells: list[str] = []
                for cell in re.findall(r"<c[ >].*?</c>", row_xml, flags=re.S):
                    cell_type = re.search(r'\bt="([^"]+)"', cell).group(1) if 't="' in cell else ""
                    value_match = re.search(r"<v>(.*?)</v>", cell, flags=re.S)
                    value = unescape(value_match.group(1)) if value_match else ""
                    if cell_type == "s" and value.isdigit():
                        index = int(value)
                        value = shared[index] if index < len(shared) else value
                    elif cell_type == "inlineStr":
                        pieces = re.findall(r"<t[^>]*>(.*?)</t>", cell, flags=re.S)
                        value = unescape("".join(pieces))
                    if value:
                        cells.append(value.strip())
                if cells and any(re.search(r"[\u4e00-\u9fff]", cell) for cell in cells):
                    rows.append("\t".join(cells))
        return "\n".join(rows)
    return ""


def _chunks(text: str, limit: int = 900) -> list[str]:
    """按段落和最大字符数切分知识文本，供本地关键词检索使用。"""
    paragraphs = [item.strip() for item in re.split(r"\n+", text) if item.strip()]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(paragraph) > limit:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            for start in range(0, len(paragraph), limit):
                chunks.append(paragraph[start : start + limit])
            continue
        if buffer and len(buffer) + len(paragraph) + 1 > limit:
            chunks.append(buffer)
            buffer = paragraph
        else:
            buffer = f"{buffer}\n{paragraph}".strip()
    if buffer:
        chunks.append(buffer)
    return chunks[:MAX_CHUNKS]


def _terms(query: str) -> list[str]:
    """把中文查询切成二元组并保留英文/数字词，作为本地检索词项。"""
    compact = re.sub(r"\s+", "", query.lower())
    chinese = re.findall(r"[\u4e00-\u9fff]+", compact)
    terms: list[str] = []
    for segment in chinese:
        if len(segment) <= 2:
            terms.append(segment)
        else:
            terms.extend(segment[index : index + 2] for index in range(len(segment) - 1))
    terms.extend(re.findall(r"[a-z0-9]{2,}", compact))
    return list(dict.fromkeys(term for term in terms if term))


class Store:
    """线程安全的 SQLite 仓储，所有业务表都通过该对象访问。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._init()

    def _connect(self) -> sqlite3.Connection:
        """创建或复用连接，并启用外键和 WAL 以兼顾一致性与并发读。"""
        if self._conn is None:
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(
                self.path,
                check_same_thread=False,
                timeout=10,
            )
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            if self.path != ":memory:":
                connection.execute("PRAGMA journal_mode = WAL")
            self._conn = connection
        return self._conn

    def _init(self) -> None:
        """初始化当前运行库的业务表、索引和默认形象配置。"""
        with self._lock:
            connection = self._connect()
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS avatar_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    name TEXT NOT NULL,
                    skin_id TEXT NOT NULL,
                    model_url TEXT NOT NULL,
                    preview_url TEXT,
                    voice_id TEXT NOT NULL,
                    voice_speed REAL NOT NULL DEFAULT 1.0,
                    speech_style TEXT NOT NULL DEFAULT 'story',
                    ui_theme TEXT NOT NULL DEFAULT 'zen_cyan',
                    license_note TEXT,
                    published INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversation_session (
                    session_id TEXT PRIMARY KEY,
                    scenic_area TEXT,
                    started_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversation_turn (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    input_mode TEXT NOT NULL,
                    user_text TEXT,
                    answer_text TEXT,
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    retrieval_source TEXT,
                    final_emotion TEXT,
                    emotion_score REAL,
                    model TEXT,
                    first_audio_ms INTEGER,
                    total_ms INTEGER,
                    interrupted INTEGER NOT NULL DEFAULT 0,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE (session_id, turn_id)
                );

                CREATE TABLE IF NOT EXISTS route_recommendation (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    interests_json TEXT NOT NULL DEFAULT '[]',
                    companions TEXT,
                    available_minutes INTEGER,
                    total_minutes INTEGER,
                    route_json TEXT NOT NULL,
                    adopted INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    rating INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_document (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    doc_type TEXT,
                    mime_type TEXT,
                    status TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    storage_path TEXT,
                    provider_doc_id TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_chunk (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id TEXT NOT NULL REFERENCES knowledge_document(id)
                        ON DELETE CASCADE,
                    ordinal INTEGER NOT NULL,
                    content TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS faq (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scenic_area TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    category TEXT,
                    priority INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (scenic_area, question)
                );

                CREATE TABLE IF NOT EXISTS admin_user (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'admin',
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                );

                CREATE TABLE IF NOT EXISTS admin_session (
                    token_hash TEXT PRIMARY KEY,
                    admin_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS admin_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER,
                    username TEXT,
                    action TEXT NOT NULL,
                    target TEXT,
                    detail TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS conversation_turn_created_idx
                    ON conversation_turn(created_at);
                CREATE INDEX IF NOT EXISTS knowledge_chunk_document_idx
                    ON knowledge_chunk(document_id);
                CREATE INDEX IF NOT EXISTS faq_area_idx
                    ON faq(scenic_area, enabled, priority DESC);
                """
            )
            row = connection.execute("SELECT id FROM avatar_profile WHERE id = 1").fetchone()
            if row is None:
                self._write_avatar(DEFAULT_AVATAR)
            connection.commit()

    def reset_for_tests(self) -> None:
        with self._lock:
            connection = self._connect()
            for table in (
                "admin_session",
                "admin_user",
                "admin_audit_log",
                "knowledge_chunk",
                "knowledge_document",
                "faq",
                "route_recommendation",
                "conversation_turn",
                "conversation_session",
                "avatar_profile",
            ):
                connection.execute(f"DROP TABLE IF EXISTS {table}")
            connection.commit()
            self._init()

    def _write_avatar(self, profile: dict[str, Any]) -> None:
        connection = self._connect()
        connection.execute(
            """
            INSERT INTO avatar_profile (
                id, name, skin_id, model_url, preview_url, voice_id, voice_speed,
                speech_style, ui_theme, license_note, published, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                skin_id = excluded.skin_id,
                model_url = excluded.model_url,
                preview_url = excluded.preview_url,
                voice_id = excluded.voice_id,
                voice_speed = excluded.voice_speed,
                speech_style = excluded.speech_style,
                ui_theme = excluded.ui_theme,
                license_note = excluded.license_note,
                published = excluded.published,
                updated_at = excluded.updated_at
            """,
            (
                profile["name"],
                profile["skin_id"],
                profile["model_url"],
                profile.get("preview_url"),
                profile["voice_id"],
                float(profile.get("voice_speed", 1.0)),
                profile.get("speech_style", "story"),
                profile.get("ui_theme", "zen_cyan"),
                profile.get("license_note"),
                int(bool(profile.get("published", False))),
                _iso(),
            ),
        )
        connection.commit()

    def get_avatar(self) -> dict[str, Any]:
        with self._lock:
            row = self._connect().execute(
                "SELECT * FROM avatar_profile WHERE id = 1"
            ).fetchone()
        if row is None:
            return dict(DEFAULT_AVATAR)
        return {
            "name": row["name"],
            "skin_id": row["skin_id"],
            "model_url": row["model_url"],
            "preview_url": row["preview_url"],
            "voice_id": row["voice_id"],
            "voice_speed": row["voice_speed"],
            "speech_style": row["speech_style"],
            "ui_theme": row["ui_theme"],
            "license_note": row["license_note"] or "",
            "published": bool(row["published"]),
            "updated_at": row["updated_at"],
        }

    def save_avatar(self, profile: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._write_avatar(profile)
        return self.get_avatar()

    def touch_session(self, session_id: str, scenic_area: str = "灵山胜境") -> None:
        timestamp = _iso()
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                INSERT INTO conversation_session (
                    session_id, scenic_area, started_at, last_seen_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    scenic_area = excluded.scenic_area,
                    last_seen_at = excluded.last_seen_at
                """,
                (session_id, scenic_area, timestamp, timestamp),
            )
            connection.commit()

    def record_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        input_mode: str,
        question: str | None,
        answer: str | None,
        citations: Iterable[dict[str, Any]] | None = None,
        retrieval_source: str | None = None,
        model: str | None = None,
        first_audio_ms: int | None = None,
        total_ms: int | None = None,
        interrupted: bool = False,
        error_code: str | None = None,
        scenic_area: str = "灵山胜境",
    ) -> None:
        """写入或更新一轮对话，并自动补充情绪、会话时间和引用信息。

        (session_id, turn_id) 唯一约束保证同一轮重复提交时只更新原记录，
        不会在后台生成重复问答。
        """
        emotion, score = infer_emotion(question)
        self.touch_session(session_id, scenic_area)
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                INSERT INTO conversation_turn (
                    session_id, turn_id, input_mode, user_text, answer_text,
                    citations_json, retrieval_source, final_emotion, emotion_score,
                    model, first_audio_ms, total_ms, interrupted, error_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, turn_id) DO UPDATE SET
                    answer_text = excluded.answer_text,
                    citations_json = excluded.citations_json,
                    retrieval_source = excluded.retrieval_source,
                    final_emotion = excluded.final_emotion,
                    emotion_score = excluded.emotion_score,
                    model = excluded.model,
                    first_audio_ms = excluded.first_audio_ms,
                    total_ms = excluded.total_ms,
                    interrupted = excluded.interrupted,
                    error_code = excluded.error_code
                """,
                (
                    session_id,
                    turn_id,
                    input_mode,
                    question,
                    answer,
                    _json(list(citations or [])),
                    retrieval_source,
                    emotion,
                    score,
                    model,
                    first_audio_ms,
                    total_ms,
                    int(interrupted),
                    error_code,
                    _iso(),
                ),
            )
            connection.commit()

    def turn_count(self) -> int:
        with self._lock:
            row = self._connect().execute(
                "SELECT COUNT(*) AS count FROM conversation_turn"
            ).fetchone()
        return int(row["count"] if row else 0)

    def recent_turns(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT * FROM conversation_turn
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._turn_row(row) for row in rows]

    @staticmethod
    def _turn_row(row: sqlite3.Row) -> dict[str, Any]:
        created = datetime.fromisoformat(row["created_at"])
        return {
            "time": created.astimezone().strftime("%H:%M:%S"),
            "created_at": row["created_at"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "question": row["user_text"] or "语音提问",
            "answer": row["answer_text"] or "",
            "mode": row["input_mode"],
            "emotion": row["final_emotion"] or "neutral",
            "citations": _loads(row["citations_json"], []),
            "retrieval_source": row["retrieval_source"],
            "first_audio_ms": row["first_audio_ms"],
            "total_ms": row["total_ms"],
            "interrupted": bool(row["interrupted"]),
            "error_code": row["error_code"],
        }

    def kpis(self) -> dict[str, Any]:
        """计算数据总览/大屏所需的今日服务人次、轮次、满意度和首音频延迟。"""
        start = _now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        start_iso = start.astimezone(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            connection = self._connect()
            session_row = connection.execute(
                """
                SELECT COUNT(DISTINCT session_id) AS count
                FROM conversation_turn WHERE created_at >= ?
                """,
                (start_iso,),
            ).fetchone()
            turn_row = connection.execute(
                """
                SELECT COUNT(*) AS count,
                       AVG(emotion_score) AS satisfaction,
                       AVG(first_audio_ms) AS first_audio
                FROM conversation_turn WHERE created_at >= ?
                """,
                (start_iso,),
            ).fetchone()
        return {
            "service_count": int(session_row["count"] or 0) if session_row else 0,
            "turn_count": int(turn_row["count"] or 0) if turn_row else 0,
            "satisfaction": round(float(turn_row["satisfaction"] or 0), 1),
            "first_audio_ms": round(float(turn_row["first_audio"] or 0)),
            "date": start.date().isoformat(),
        }

    def daily_trend(self, days: int = 7) -> list[dict[str, Any]]:
        start = _now().astimezone().date() - timedelta(days=days - 1)
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT substr(created_at, 1, 10) AS day,
                       COUNT(DISTINCT session_id) AS service_count,
                       COUNT(*) AS turn_count,
                       AVG(emotion_score) AS satisfaction
                FROM conversation_turn
                WHERE created_at >= ?
                GROUP BY day ORDER BY day
                """,
                (start.isoformat(),),
            ).fetchall()
        by_day = {row["day"]: row for row in rows}
        result: list[dict[str, Any]] = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            row = by_day.get(day.isoformat())
            result.append(
                {
                    "date": day.strftime("%m-%d"),
                    "service_count": int(row["service_count"] or 0) if row else 0,
                    "turn_count": int(row["turn_count"] or 0) if row else 0,
                    "satisfaction": round(float(row["satisfaction"] or 0), 1) if row else 0,
                }
            )
        return result

    def hourly(self) -> list[dict[str, Any]]:
        day = _now().astimezone().date().isoformat()
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT substr(created_at, 12, 2) AS hour,
                       COUNT(DISTINCT session_id) AS service_count,
                       COUNT(*) AS turn_count
                FROM conversation_turn
                WHERE substr(created_at, 1, 10) = ?
                GROUP BY hour ORDER BY hour
                """,
                (day,),
            ).fetchall()
        return [
            {
                "hour": f"{row['hour']}:00",
                "service_count": int(row["service_count"] or 0),
                "turn_count": int(row["turn_count"] or 0),
            }
            for row in rows
        ]

    def hot_questions(self, limit: int = 5) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT user_text AS question, COUNT(*) AS count
                FROM conversation_turn
                WHERE user_text IS NOT NULL AND trim(user_text) <> ''
                GROUP BY user_text ORDER BY count DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {"question": row["question"], "count": int(row["count"])} for row in rows
        ]

    def sentiment(self) -> dict[str, Any]:
        """聚合游客感受度：情感比例、七日趋势、关注点和代表性原话。"""
        with self._lock:
            connection = self._connect()
            counts = {
                row["final_emotion"] or "neutral": int(row["count"])
                for row in connection.execute(
                    """
                    SELECT final_emotion, COUNT(*) AS count
                    FROM conversation_turn GROUP BY final_emotion
                    """
                ).fetchall()
            }
            total = sum(counts.values())
            rows = connection.execute(
                """
                SELECT session_id, turn_id, user_text, final_emotion, created_at
                FROM conversation_turn
                WHERE user_text IS NOT NULL
                ORDER BY created_at DESC
                """
            ).fetchall()
            trend_rows = connection.execute(
                """
                SELECT substr(created_at, 1, 10) AS day,
                       SUM(CASE WHEN final_emotion = 'positive' THEN 1 ELSE 0 END) AS positive,
                       SUM(CASE WHEN final_emotion = 'neutral' OR final_emotion IS NULL
                           THEN 1 ELSE 0 END) AS neutral,
                       SUM(CASE WHEN final_emotion = 'negative' THEN 1 ELSE 0 END) AS negative
                FROM conversation_turn
                WHERE created_at >= ?
                GROUP BY day ORDER BY day
                """,
                ((_now().astimezone().date() - timedelta(days=6)).isoformat(),),
            ).fetchall()

        if total == 0:
            return {"sample_size": 0}
        summary = {
            "positive": counts.get("positive", 0) / total,
            "neutral": counts.get("neutral", 0) / total,
            "negative": counts.get("negative", 0) / total,
            "satisfaction": round(
                sum(
                    {"positive": 4.5, "neutral": 3.5, "negative": 2.0}.get(
                        row["final_emotion"] or "neutral", 3.5
                    )
                    for row in rows
                )
                / total,
                1,
            ),
        }
        trend_by_day = {row["day"]: row for row in trend_rows}
        trend: list[dict[str, Any]] = []
        start = _now().astimezone().date() - timedelta(days=6)
        for offset in range(7):
            day = start + timedelta(days=offset)
            row = trend_by_day.get(day.isoformat())
            day_total = (
                int(
                    (row["positive"] or 0)
                    + (row["neutral"] or 0)
                    + (row["negative"] or 0)
                )
                if row
                else 0
            )
            trend.append(
                {
                    "date": day.strftime("%m-%d"),
                    "positive": (row["positive"] / day_total) if day_total else 0,
                    "neutral": (row["neutral"] / day_total) if day_total else 0,
                    "negative": (row["negative"] / day_total) if day_total else 0,
                }
            )

        topic_counter: Counter[str] = Counter()
        topic_emotion: dict[str, Counter[str]] = {}
        for row in rows:
            topic = _topic(row["user_text"])
            topic_counter[topic] += 1
            topic_emotion.setdefault(topic, Counter())[row["final_emotion"] or "neutral"] += 1
        topics = [
            {
                "topic": topic,
                "count": count,
                "sentiment": topic_emotion[topic].most_common(1)[0][0],
            }
            for topic, count in topic_counter.most_common(8)
        ]

        quotes: list[dict[str, str]] = []
        for emotion in ("positive", "neutral", "negative"):
            candidate = next(
                (row for row in rows if (row["final_emotion"] or "neutral") == emotion),
                None,
            )
            if candidate:
                quotes.append(
                    {
                        "sentiment": emotion,
                        "text": (candidate["user_text"] or "")[:120],
                    }
                )
        suggestions = self._suggestions(topic_counter, counts, total)
        return {
            "sample_size": total,
            "summary": summary,
            "trend": trend,
            "topics": topics,
            "suggestions": suggestions,
            "representative_quotes": quotes,
            "estimated": True,
        }

    @staticmethod
    def _suggestions(
        topics: Counter[str],
        counts: dict[str, int],
        total: int,
    ) -> list[str]:
        suggestions: list[str] = []
        if counts.get("negative", 0):
            suggestions.append(
                "负向样本主要集中在等待、体力或信息不确定性，建议补充现场引导与替代路线。"
            )
        if topics.get("表演场次与时间"):
            suggestions.append(
                "补充分时段表演公告，并在回答中明确资料来源与更新时间。"
            )
        if topics.get("路线与体力安排"):
            suggestions.append(
                "为老人、儿童和半日游游客补充休息点、厕所与电梯信息。"
            )
        if topics.get("票价与开放时间"):
            suggestions.append(
                "将票价、免票政策和开放时间整理为高优先级 FAQ，避免过期答案。"
            )
        if not suggestions:
            suggestions.append(
                f"当前累计 {total} 轮真实对话，建议继续扩充样本后再判断服务改进优先级。"
            )
        return suggestions

    def dashboard_health(self) -> dict[str, Any]:
        """计算打断率、知识命中率和平均首音频延迟。"""
        with self._lock:
            row = self._connect().execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(interrupted) AS interrupted,
                       SUM(CASE WHEN citations_json <> '[]' THEN 1 ELSE 0 END) AS cited,
                       AVG(first_audio_ms) AS first_audio
                FROM conversation_turn
                """
            ).fetchone()
        total = int(row["total"] or 0) if row else 0
        return {
            "total_turns": total,
            "interrupt_rate": round((row["interrupted"] or 0) / total, 3) if total else 0,
            "kb_hit_rate": round((row["cited"] or 0) / total, 3) if total else 0,
            "avg_first_audio_ms": round(float(row["first_audio"] or 0)) if row else 0,
        }

    def record_route(
        self,
        *,
        session_id: str | None,
        interests: list[str],
        companions: str,
        available_minutes: int,
        total_minutes: int,
        route: list[dict[str, Any]],
    ) -> int:
        """保存一次路线推荐结果并返回数据库主键。"""
        with self._lock:
            connection = self._connect()
            cursor = connection.execute(
                """
                INSERT INTO route_recommendation (
                    session_id, interests_json, companions, available_minutes,
                    total_minutes, route_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    _json(interests),
                    companions,
                    available_minutes,
                    total_minutes,
                    _json(route),
                    _iso(),
                ),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def route_analytics(self) -> dict[str, Any]:
        """统计路线生成、采纳、完成、评分和兴趣分布。"""
        with self._lock:
            rows = self._connect().execute(
                "SELECT * FROM route_recommendation ORDER BY created_at DESC"
            ).fetchall()
        if not rows:
            return {"generated": 0}
        interest_counter: Counter[str] = Counter()
        adopted = 0
        completed = 0
        ratings: list[int] = []
        for row in rows:
            interest_counter.update(_loads(row["interests_json"], []))
            adopted += int(bool(row["adopted"]))
            completed += int(bool(row["completed"]))
            if row["rating"]:
                ratings.append(int(row["rating"]))
        total_interests = sum(interest_counter.values()) or 1
        return {
            "generated": len(rows),
            "adopted": adopted,
            "completed": completed,
            "average_rating": round(sum(ratings) / len(ratings), 1)
            if ratings
            else None,
            "interests": [
                {"name": name, "share": round(count / total_interests, 2)}
                for name, count in interest_counter.most_common()
            ],
        }

    def adopt_route(self, route_id: int) -> bool:
        with self._lock:
            connection = self._connect()
            cursor = connection.execute(
                "UPDATE route_recommendation SET adopted = 1 WHERE id = ?",
                (route_id,),
            )
            connection.commit()
        return cursor.rowcount > 0

    def add_document(
        self,
        *,
        filename: str,
        doc_type: str,
        mime_type: str,
        content: bytes,
    ) -> dict[str, Any]:
        """保存上传文件，提取文本并写入本地知识分块。"""
        document_id = uuid.uuid4().hex
        suffix = Path(filename).suffix.lower()
        storage_path = settings.local_knowledge_dir / f"{document_id}{suffix}"
        settings.local_knowledge_dir.mkdir(parents=True, exist_ok=True)
        storage_path.write_bytes(content)

        text = extract_document_text(filename, content)
        pieces = _chunks(text, limit=900)
        status = "indexed_local" if pieces else "stored"
        error = None
        if suffix == ".pdf" and not text:
            error = "当前本地模式不解析 PDF；已保存原文件，配置 Dify 后可提交解析。"
        timestamp = _iso()
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                INSERT INTO knowledge_document (
                    id, filename, doc_type, mime_type, status, chunk_count,
                    storage_path, error_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    filename,
                    doc_type,
                    mime_type,
                    status,
                    len(pieces),
                    str(storage_path),
                    error,
                    timestamp,
                    timestamp,
                ),
            )
            connection.executemany(
                """
                INSERT INTO knowledge_chunk (document_id, ordinal, content)
                VALUES (?, ?, ?)
                """,
                [
                    (document_id, index, piece)
                    for index, piece in enumerate(pieces)
                ],
            )
            connection.commit()
        return self.get_document(document_id) or {}

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connect().execute(
                "SELECT * FROM knowledge_document WHERE id = ?",
                (document_id,),
            ).fetchone()
        return self._document_row(row) if row else None

    @staticmethod
    def _document_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "filename": row["filename"],
            "doc_type": row["doc_type"] or "景区资料",
            "status": row["status"],
            "chunk_count": int(row["chunk_count"] or 0),
            "updated_at": row["updated_at"],
            "provider_doc_id": row["provider_doc_id"],
            "error_message": row["error_message"],
        }

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connect().execute(
                "SELECT * FROM knowledge_document ORDER BY created_at DESC"
            ).fetchall()
        return [self._document_row(row) for row in rows]

    def find_document_by_filename(self, filename: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connect().execute(
                """
                SELECT * FROM knowledge_document
                WHERE filename = ? ORDER BY created_at DESC LIMIT 1
                """,
                (filename,),
            ).fetchone()
        return self._document_row(row) if row else None

    def mark_document_provider(
        self,
        document_id: str,
        provider_doc_id: str,
        status: str = "dify_submitted",
    ) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                UPDATE knowledge_document
                SET provider_doc_id = ?, status = ?, error_message = NULL, updated_at = ?
                WHERE id = ?
                """,
                (provider_doc_id, status, _iso(), document_id),
            )
            connection.commit()
        return self.get_document(document_id)

    def mark_document_error(self, document_id: str, message: str) -> None:
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                UPDATE knowledge_document
                SET status = 'local_only', error_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (message[:800], _iso(), document_id),
            )
            connection.commit()

    def delete_document(self, document_id: str) -> dict[str, Any] | None:
        document = self.get_document(document_id)
        if not document:
            return None
        with self._lock:
            connection = self._connect()
            connection.execute(
                "DELETE FROM knowledge_document WHERE id = ?",
                (document_id,),
            )
            connection.commit()
        storage = document.get("storage_path")
        if storage:
            try:
                Path(storage).unlink(missing_ok=True)
            except OSError:
                pass
        return document

    def search_knowledge(
        self,
        query: str,
        top_k: int = 4,
    ) -> list[dict[str, Any]]:
        """在本地知识分块和 FAQ 中执行关键词检索并返回 Top-K。

        Dify 不可用时由该函数承担语义检索的降级职责；FAQ 命中后会累加
        hit_count，供后台判断高频问题。
        """
        terms = _terms(query)
        if not terms:
            return []
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT c.content, c.document_id, d.filename
                FROM knowledge_chunk c
                JOIN knowledge_document d ON d.id = c.document_id
                WHERE d.status IN ('indexed_local', 'dify_submitted', 'local_only')
                """
            ).fetchall()
            faqs = self._connect().execute(
                """
                SELECT id, question, answer, category, priority FROM faq
                WHERE enabled = 1 ORDER BY priority DESC, hit_count DESC
                """
            ).fetchall()
        documents: list[dict[str, Any]] = []
        for row in rows:
            documents.append(
                {
                    "content": row["content"],
                    "source": row["filename"],
                    "priority": 0,
                }
            )
        for row in faqs:
            documents.append(
                {
                    "content": f"{row['question']}\n{row['answer']}",
                    "source": f"FAQ · {row['category'] or '常见问题'}",
                    "priority": int(row["priority"] or 0),
                    "faq_id": int(row["id"]),
                }
            )

        total_documents = len(documents)
        document_frequency: Counter[str] = Counter()
        token_counts: list[Counter[str]] = []
        for document in documents:
            content = document["content"].lower()
            counts = Counter({term: content.count(term) for term in terms})
            token_counts.append(counts)
            document_frequency.update(term for term, count in counts.items() if count)

        idf = {
            term: math.log((total_documents + 1) / (document_frequency[term] + 1)) + 1
            for term in terms
        }
        average_length = (
            sum(len(document["content"]) for document in documents) / total_documents
            if total_documents
            else 1
        )
        raw_scores: list[float] = []
        for document, counts in zip(documents, token_counts, strict=True):
            term_score = sum(
                idf[term] * (1 + math.log(count))
                for term, count in counts.items()
                if count
            )
            length_norm = 0.75 + 0.25 * (len(document["content"]) / max(average_length, 1))
            raw_scores.append(
                ((term_score / length_norm) + document["priority"] * 0.01)
                if term_score
                else 0
            )

        best = max(raw_scores, default=0)
        scored: list[dict[str, Any]] = []
        if best > 0:
            for document, raw in zip(documents, raw_scores, strict=True):
                if raw <= 0:
                    continue
                score = 0.35 + 0.64 * (raw / best)
                scored.append(
                    {
                        "content": document["content"][:900],
                        "score": round(min(score, 0.99), 3),
                        "source": document["source"],
                        "faq_id": document.get("faq_id"),
                    }
                )
        scored.sort(key=lambda item: item["score"], reverse=True)
        results = scored[:top_k]
        faq_ids = [item["faq_id"] for item in results if item.get("faq_id")]
        if faq_ids:
            with self._lock:
                connection = self._connect()
                placeholders = ",".join("?" for _ in faq_ids)
                connection.execute(
                    f"UPDATE faq SET hit_count = hit_count + 1 WHERE id IN ({placeholders})",
                    faq_ids,
                )
                connection.commit()
        return results

    def list_faqs(self, scenic_area: str = "灵山胜境") -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connect().execute(
                """
                SELECT * FROM faq
                WHERE scenic_area = ?
                ORDER BY priority DESC, hit_count DESC, id DESC
                """,
                (scenic_area,),
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "question": row["question"],
                "answer": row["answer"],
                "category": row["category"] or "其他",
                "priority": int(row["priority"]),
                "enabled": bool(row["enabled"]),
                "hits": int(row["hit_count"]),
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def save_faq(
        self,
        *,
        faq_id: str | None,
        scenic_area: str,
        question: str,
        answer: str,
        category: str,
        priority: int,
        enabled: bool,
    ) -> dict[str, Any]:
        """新增或更新 FAQ；同一景区下相同问题通过唯一键去重。"""
        timestamp = _iso()
        with self._lock:
            connection = self._connect()
            if faq_id:
                connection.execute(
                    """
                    UPDATE faq SET scenic_area = ?, question = ?, answer = ?,
                        category = ?, priority = ?, enabled = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        scenic_area,
                        question,
                        answer,
                        category,
                        priority,
                        int(enabled),
                        timestamp,
                        int(faq_id),
                    ),
                )
                saved_id = faq_id
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO faq (
                        scenic_area, question, answer, category, priority,
                        enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(scenic_area, question) DO UPDATE SET
                        answer = excluded.answer,
                        category = excluded.category,
                        priority = excluded.priority,
                        enabled = excluded.enabled,
                        updated_at = excluded.updated_at
                    """,
                    (
                        scenic_area,
                        question,
                        answer,
                        category,
                        priority,
                        int(enabled),
                        timestamp,
                        timestamp,
                    ),
                )
                saved_id = str(cursor.lastrowid)
                if not saved_id or saved_id == "0":
                    selected = connection.execute(
                        """
                        SELECT id FROM faq WHERE scenic_area = ? AND question = ?
                        """,
                        (scenic_area, question),
                    ).fetchone()
                    saved_id = str(selected["id"]) if selected else ""
            connection.commit()
        faqs = {item["id"]: item for item in self.list_faqs(scenic_area)}
        return faqs.get(str(saved_id), {})

    def delete_faq(self, faq_id: str) -> bool:
        with self._lock:
            connection = self._connect()
            cursor = connection.execute("DELETE FROM faq WHERE id = ?", (int(faq_id),))
            connection.commit()
        return cursor.rowcount > 0

    # ---------- 管理端账号、会话与审计 ----------

    def admin_count(self) -> int:
        with self._lock:
            connection = self._connect()
            row = connection.execute("SELECT COUNT(*) AS total FROM admin_user").fetchone()
        return int(row["total"])

    def create_admin(
        self,
        *,
        username: str,
        password_hash: str,
        salt: str,
        role: str = "admin",
    ) -> dict[str, Any]:
        with self._lock:
            connection = self._connect()
            cursor = connection.execute(
                """
                INSERT INTO admin_user (username, password_hash, salt, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, password_hash, salt, role, _iso()),
            )
            connection.commit()
            admin_id = int(cursor.lastrowid)
        return self.get_admin_by_id(admin_id) or {}

    def get_admin(self, username: str) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            row = connection.execute(
                "SELECT * FROM admin_user WHERE username = ?", (username,)
            ).fetchone()
        return dict(row) if row else None

    def get_admin_case_insensitive(self, username: str) -> dict[str, Any] | None:
        """按忽略大小写查找管理员。

        登录时管理员可能把账号大小写输错，账号本身不应因此被判成"不存在"。
        """
        with self._lock:
            connection = self._connect()
            row = connection.execute(
                "SELECT * FROM admin_user WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone()
        return dict(row) if row else None

    def get_admin_by_id(self, admin_id: int) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            row = connection.execute(
                "SELECT * FROM admin_user WHERE id = ?", (int(admin_id),)
            ).fetchone()
        return dict(row) if row else None

    def touch_admin_login(self, admin_id: int) -> None:
        with self._lock:
            connection = self._connect()
            connection.execute(
                "UPDATE admin_user SET last_login_at = ? WHERE id = ?",
                (_iso(), int(admin_id)),
            )
            connection.commit()

    def create_session(self, *, token_hash: str, admin_id: int, expires_at: str) -> None:
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                INSERT INTO admin_session (token_hash, admin_id, created_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, 0)
                """,
                (token_hash, int(admin_id), _iso(), expires_at),
            )
            connection.commit()

    def get_session(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            row = connection.execute(
                "SELECT * FROM admin_session WHERE token_hash = ?", (token_hash,)
            ).fetchone()
        return dict(row) if row else None

    def revoke_session(self, token_hash: str) -> bool:
        with self._lock:
            connection = self._connect()
            cursor = connection.execute(
                "UPDATE admin_session SET revoked = 1 WHERE token_hash = ?", (token_hash,)
            )
            connection.commit()
        return cursor.rowcount > 0

    def record_audit(
        self,
        *,
        admin_id: int | None,
        username: str | None,
        action: str,
        target: str | None = None,
        detail: str | None = None,
    ) -> None:
        with self._lock:
            connection = self._connect()
            connection.execute(
                """
                INSERT INTO admin_audit_log (admin_id, username, action, target, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (admin_id, username, action, target, detail, _iso()),
            )
            connection.commit()

    def list_audit(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            connection = self._connect()
            rows = connection.execute(
                "SELECT * FROM admin_audit_log ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


store = Store(settings.guide_db_path)

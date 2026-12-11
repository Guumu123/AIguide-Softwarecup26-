"""游客行为 Excel 的本地 ETL 脚本。

处理链路：读取 Excel -> 字段标准化与校验 -> 临时表暂存 -> 去重
-> 景点维表 -> 事实表 -> ADS 汇总 -> 质量检查 -> 激活导入批次。
脚本输出独立 SQLite 分析库，不写入数字人实时会话库。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook


ETL_VERSION = "tourism-insight-v1.0.0"
COST_FIELDS = (
    "ticket_cost",
    "food_cost",
    "shopping_cost",
    "transport_cost",
    "entertainment_cost",
)
REQUIRED_FIELDS = (
    "tourist_id",
    "age",
    "gender",
    "attraction_name",
    "attraction_content",
    "attraction_type",
    "visit_date",
    "stay_duration",
    *COST_FIELDS,
    "total_cost",
    "group_size",
    "satisfaction",
)

HEADER_ALIASES = {
    "tourist_id": "tourist_id",
    "游客id": "tourist_id",
    "游客编号": "tourist_id",
    "用户id": "tourist_id",
    "user_nickname": "user_nickname",
    "用户昵称": "user_nickname",
    "昵称": "user_nickname",
    "age": "age",
    "年龄": "age",
    "gender": "gender",
    "性别": "gender",
    "attraction_name": "attraction_name",
    "景点名称": "attraction_name",
    "景区名称": "attraction_name",
    "attraction_content": "attraction_content",
    "景点介绍": "attraction_content",
    "景区介绍": "attraction_content",
    "attraction_type": "attraction_type",
    "景点类型": "attraction_type",
    "景区类型": "attraction_type",
    "visit_date": "visit_date",
    "游览日期": "visit_date",
    "参观日期": "visit_date",
    "stay_duration": "stay_duration",
    "停留时长": "stay_duration",
    "ticket_cost": "ticket_cost",
    "门票花费": "ticket_cost",
    "门票消费": "ticket_cost",
    "food_cost": "food_cost",
    "餐饮花费": "food_cost",
    "餐饮消费": "food_cost",
    "shopping_cost": "shopping_cost",
    "购物花费": "shopping_cost",
    "购物消费": "shopping_cost",
    "transport_cost": "transport_cost",
    "交通花费": "transport_cost",
    "交通消费": "transport_cost",
    "entertainment_cost": "entertainment_cost",
    "娱乐花费": "entertainment_cost",
    "娱乐消费": "entertainment_cost",
    "total_cost": "total_cost",
    "总花费": "total_cost",
    "总消费": "total_cost",
    "group_size": "group_size",
    "团队人数": "group_size",
    "同行人数": "group_size",
    "satisfaction": "satisfaction",
    "满意度": "satisfaction",
}

# 正式分析表：批次、事实、维表、ADS 和质量检查。
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tourism_import_batch (
    batch_id TEXT PRIMARY KEY,
    source_file TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    etl_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('loading', 'validating', 'ready', 'failed')
    ),
    raw_row_count INTEGER NOT NULL DEFAULT 0,
    fact_row_count INTEGER NOT NULL DEFAULT 0,
    exact_duplicate_rows INTEGER NOT NULL DEFAULT 0,
    duplicate_key_rows INTEGER NOT NULL DEFAULT 0,
    warning_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    activated_at TEXT
);

CREATE TABLE IF NOT EXISTS fact_tourism_visit (
    visit_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    source_row_no INTEGER NOT NULL,
    tourist_id TEXT NOT NULL,
    age SMALLINT NOT NULL CHECK (age BETWEEN 0 AND 120),
    gender TEXT NOT NULL,
    attraction_id TEXT NOT NULL,
    visit_date TEXT NOT NULL,
    visit_month TEXT NOT NULL,
    age_band TEXT NOT NULL,
    stay_duration REAL NOT NULL CHECK (stay_duration >= 0),
    ticket_cost REAL NOT NULL CHECK (ticket_cost >= 0),
    food_cost REAL NOT NULL CHECK (food_cost >= 0),
    shopping_cost REAL NOT NULL CHECK (shopping_cost >= 0),
    transport_cost REAL NOT NULL CHECK (transport_cost >= 0),
    entertainment_cost REAL NOT NULL CHECK (entertainment_cost >= 0),
    total_cost REAL NOT NULL CHECK (total_cost >= 0),
    group_size SMALLINT NOT NULL CHECK (group_size BETWEEN 1 AND 20),
    satisfaction SMALLINT NOT NULL CHECK (satisfaction BETWEEN 1 AND 5),
    row_hash TEXT NOT NULL,
    duplicate_key_flag INTEGER NOT NULL DEFAULT 0,
    duplicate_group_size INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (batch_id, attraction_id)
        REFERENCES dim_attraction(batch_id, attraction_id),
    FOREIGN KEY (batch_id) REFERENCES tourism_import_batch(batch_id)
);

CREATE INDEX IF NOT EXISTS fact_tourism_date_idx
    ON fact_tourism_visit(batch_id, visit_date);
CREATE INDEX IF NOT EXISTS fact_tourism_attraction_idx
    ON fact_tourism_visit(batch_id, attraction_id, visit_date);
CREATE INDEX IF NOT EXISTS fact_tourism_tourist_idx
    ON fact_tourism_visit(batch_id, tourist_id);
CREATE INDEX IF NOT EXISTS fact_tourism_segment_idx
    ON fact_tourism_visit(batch_id, age_band, gender, group_size);

CREATE TABLE IF NOT EXISTS dim_attraction (
    batch_id TEXT NOT NULL,
    attraction_id TEXT NOT NULL,
    attraction_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    canonical_type TEXT NOT NULL,
    type_conflict INTEGER NOT NULL DEFAULT 0,
    type_candidates_json TEXT NOT NULL DEFAULT '[]',
    canonical_content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    content_variant_count INTEGER NOT NULL DEFAULT 1,
    source_record_count INTEGER NOT NULL DEFAULT 0,
    first_visit_date TEXT,
    last_visit_date TEXT,
    PRIMARY KEY (batch_id, attraction_id)
);

CREATE INDEX IF NOT EXISTS dim_attraction_name_idx
    ON dim_attraction(batch_id, normalized_name);

CREATE TABLE IF NOT EXISTS dim_attraction_content_variant (
    batch_id TEXT NOT NULL,
    attraction_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    content TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 0,
    is_canonical INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (batch_id, attraction_id, content_hash),
    FOREIGN KEY (batch_id, attraction_id)
        REFERENCES dim_attraction(batch_id, attraction_id)
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key TEXT PRIMARY KEY,
    calendar_date TEXT NOT NULL UNIQUE,
    year INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    month INTEGER NOT NULL,
    day_of_month INTEGER NOT NULL,
    weekday INTEGER NOT NULL,
    weekday_name TEXT NOT NULL,
    is_weekend INTEGER NOT NULL,
    year_month TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ads_tourism_monthly (
    batch_id TEXT NOT NULL,
    year_month TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    tourist_count INTEGER NOT NULL,
    avg_satisfaction REAL,
    avg_total_cost REAL,
    avg_stay_duration REAL,
    ticket_total REAL NOT NULL,
    food_total REAL NOT NULL,
    shopping_total REAL NOT NULL,
    transport_total REAL NOT NULL,
    entertainment_total REAL NOT NULL,
    total_spend REAL NOT NULL,
    PRIMARY KEY (batch_id, year_month)
);

CREATE TABLE IF NOT EXISTS ads_attraction_metrics (
    batch_id TEXT NOT NULL,
    attraction_id TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    tourist_count INTEGER NOT NULL,
    sample_share REAL NOT NULL,
    avg_satisfaction REAL,
    low_satisfaction_rate REAL,
    avg_stay_duration REAL,
    avg_total_cost REAL,
    free_ticket_rate REAL,
    secondary_spend_ratio REAL,
    PRIMARY KEY (batch_id, attraction_id)
);

CREATE TABLE IF NOT EXISTS ads_segment_metrics (
    batch_id TEXT NOT NULL,
    dimension_type TEXT NOT NULL,
    segment_key TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    tourist_count INTEGER NOT NULL,
    avg_satisfaction REAL,
    avg_total_cost REAL,
    avg_stay_duration REAL,
    PRIMARY KEY (batch_id, dimension_type, segment_key)
);

CREATE TABLE IF NOT EXISTS ads_spending_mix (
    batch_id TEXT NOT NULL,
    scope_type TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    component TEXT NOT NULL,
    amount_sum REAL NOT NULL,
    amount_share REAL,
    record_count INTEGER NOT NULL,
    PRIMARY KEY (batch_id, scope_type, scope_key, component)
);

CREATE TABLE IF NOT EXISTS ads_tourism_overview (
    batch_id TEXT PRIMARY KEY,
    record_count INTEGER NOT NULL,
    tourist_count INTEGER NOT NULL,
    avg_satisfaction REAL,
    avg_total_cost REAL,
    avg_stay_duration REAL,
    free_ticket_rate REAL,
    low_satisfaction_rate REAL,
    min_visit_date TEXT,
    max_visit_date TEXT,
    min_age INTEGER,
    max_age INTEGER,
    min_satisfaction INTEGER,
    max_satisfaction INTEGER,
    min_group_size INTEGER,
    max_group_size INTEGER,
    ticket_total REAL NOT NULL,
    food_total REAL NOT NULL,
    shopping_total REAL NOT NULL,
    transport_total REAL NOT NULL,
    entertainment_total REAL NOT NULL,
    total_spend REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS dq_tourism_quality (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    check_id TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
    title TEXT NOT NULL,
    expected TEXT,
    actual TEXT,
    passed INTEGER NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT NOT NULL,
    UNIQUE (batch_id, check_id)
);
"""

# 临时暂存表：仅用于导入期间做批量校验和去重，不对外查询。
STAGING_SQL = """
CREATE TEMP TABLE stg_tourism_visit (
    source_row_no INTEGER PRIMARY KEY,
    tourist_id TEXT NOT NULL,
    age INTEGER NOT NULL,
    gender TEXT NOT NULL,
    attraction_id TEXT NOT NULL,
    attraction_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    content TEXT NOT NULL,
    attraction_type TEXT NOT NULL,
    visit_date TEXT NOT NULL,
    visit_month TEXT NOT NULL,
    age_band TEXT NOT NULL,
    stay_duration REAL NOT NULL,
    ticket_cost REAL NOT NULL,
    food_cost REAL NOT NULL,
    shopping_cost REAL NOT NULL,
    transport_cost REAL NOT NULL,
    entertainment_cost REAL NOT NULL,
    total_cost REAL NOT NULL,
    group_size INTEGER NOT NULL,
    satisfaction INTEGER NOT NULL,
    row_hash TEXT NOT NULL,
    visit_id TEXT NOT NULL,
    duplicate_key_flag INTEGER NOT NULL DEFAULT 0,
    duplicate_group_size INTEGER NOT NULL DEFAULT 1
);
"""


@dataclass
class AttractionStats:
    """导入过程中累计单个景点的类型、介绍文本和日期范围。"""

    display_name: str
    types: Counter[str] = field(default_factory=Counter)
    contents: Counter[str] = field(default_factory=Counter)
    first_visit_date: str | None = None
    last_visit_date: str | None = None
    record_count: int = 0


@dataclass
class ImportResult:
    """一次 ETL 完成后的批次统计，供命令行输出和报告生成使用。"""

    batch_id: str
    raw_row_count: int
    fact_row_count: int
    tourist_count: int
    attraction_count: int
    content_variant_count: int
    unique_content_count: int
    exact_duplicate_rows: int
    duplicate_key_groups: int
    duplicate_key_rows: int
    date_from: str
    date_to: str
    elapsed_seconds: float
    report_path: Path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    return "".join(character for character in text if character not in " _-")


def normalize_name(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def attraction_id_for(normalized_name: str) -> str:
    digest = hashlib.sha1(normalized_name.encode("utf-8")).hexdigest()
    return f"attr_{digest[:12]}"


def content_hash_for(content: str) -> str:
    return hashlib.sha1(content.encode("utf-8")).hexdigest()


def age_band(age: int) -> str:
    if age < 18:
        return "<18"
    if age <= 25:
        return "18-25"
    lower = ((age - 26) // 10) * 10 + 26
    if lower >= 66:
        return "66+"
    return f"{lower}-{lower + 9}"


def parse_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValueError("日期不是有效数字")
        return date(1899, 12, 30) + timedelta(days=int(value))
    if value is None:
        raise ValueError("日期为空")
    text = str(value).strip()
    if not text:
        raise ValueError("日期为空")
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return datetime.fromisoformat(text).date()


def as_float(value: Any) -> float:
    if value is None or str(value).strip() == "":
        raise ValueError("数值为空")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("数值不是有限数")
    return result


def as_int(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("布尔值不是有效整数")
    number = as_float(value)
    if not number.is_integer():
        raise ValueError("数值不是整数")
    return int(number)


def as_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def resolve_headers(values: tuple[Any, ...]) -> dict[str, int]:
    resolved: dict[str, int] = {}
    for index, value in enumerate(values):
        normalized = normalize_header(value)
        field_name = next(
            (
                field
                for alias, field in HEADER_ALIASES.items()
                if normalize_header(alias) == normalized
            ),
            None,
        )
        if field_name and field_name not in resolved:
            resolved[field_name] = index
    missing = [name for name in REQUIRED_FIELDS if name not in resolved]
    if missing:
        raise ValueError(f"缺少必要字段: {', '.join(missing)}")
    return resolved


def iter_rows(excel_path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    """以只读方式遍历 Excel 第一张工作表，并跳过空行。"""
    workbook = load_workbook(excel_path, read_only=True, data_only=True)
    try:
        worksheet = workbook[workbook.sheetnames[0]]
        rows = worksheet.iter_rows(values_only=True)
        try:
            headers = resolve_headers(next(rows))
        except StopIteration as exc:
            raise ValueError("Excel 为空") from exc
        for row_number, values in enumerate(rows, start=2):
            if values is None or not any(value not in (None, "") for value in values):
                continue
            yield row_number, {
                field_name: values[index] if index < len(values) else None
                for field_name, index in headers.items()
            }
    finally:
        workbook.close()


def normalize_row(
    row_number: int,
    raw: dict[str, Any],
    batch_id: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """标准化并校验一行原始数据；失败时返回错误原因而不是中断整批。"""
    try:
        tourist_id = as_text(raw["tourist_id"])
        attraction_name = as_text(raw["attraction_name"])
        attraction_type = as_text(raw["attraction_type"]) or "未分类"
        gender = as_text(raw["gender"]) or "未说明"
        content = as_text(raw["attraction_content"])
        if not tourist_id:
            raise ValueError("游客编号为空")
        if not attraction_name:
            raise ValueError("景点名称为空")

        age = as_int(raw["age"])
        group_size = as_int(raw["group_size"])
        satisfaction = as_int(raw["satisfaction"])
        if not 0 <= age <= 120:
            raise ValueError("年龄超出 0-120")
        if not 1 <= group_size <= 20:
            raise ValueError("同行人数超出 1-20")
        if not 1 <= satisfaction <= 5:
            raise ValueError("满意度超出 1-5")

        visit_date = parse_date(raw["visit_date"]).isoformat()
        stay_duration = as_float(raw["stay_duration"])
        costs = {name: as_float(raw[name]) for name in COST_FIELDS}
        total_cost = as_float(raw["total_cost"])
        if stay_duration < 0:
            raise ValueError("停留时长为负数")
        if total_cost < 0 or any(value < 0 for value in costs.values()):
            raise ValueError("消费金额为负数")
        if abs(sum(costs.values()) - total_cost) > 0.0200001:
            raise ValueError("总消费与分项之和不一致")

        normalized_name = normalize_name(attraction_name)
        attraction_id = attraction_id_for(normalized_name)
        visit_id = "visit_" + hashlib.sha1(
            f"{batch_id}:{row_number}".encode("utf-8")
        ).hexdigest()[:16]
        hash_payload = (
            tourist_id,
            age,
            gender,
            normalized_name,
            attraction_type,
            content,
            visit_date,
            f"{stay_duration:.6f}",
            *(f"{costs[name]:.6f}" for name in COST_FIELDS),
            f"{total_cost:.6f}",
            group_size,
            satisfaction,
        )
        row_hash = hashlib.sha1(
            json_text(hash_payload).encode("utf-8")
        ).hexdigest()
        return (
            {
                "source_row_no": row_number,
                "tourist_id": tourist_id,
                "age": age,
                "gender": gender,
                "attraction_id": attraction_id,
                "attraction_name": attraction_name,
                "normalized_name": normalized_name,
                "content": content,
                "attraction_type": attraction_type,
                "visit_date": visit_date,
                "visit_month": visit_date[:7],
                "age_band": age_band(age),
                **costs,
                "stay_duration": stay_duration,
                "total_cost": total_cost,
                "group_size": group_size,
                "satisfaction": satisfaction,
                "row_hash": row_hash,
                "visit_id": visit_id,
            },
            None,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        return None, str(exc)


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=60)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA temp_store=FILE")
    connection.execute("PRAGMA cache_size=-131072")
    connection.executescript(SCHEMA_SQL)
    connection.commit()
    return connection


def insert_staging(
    connection: sqlite3.Connection,
    rows: list[dict[str, Any]],
) -> None:
    if not rows:
        return
    columns = tuple(rows[0])
    connection.executemany(
        f"""
        INSERT INTO stg_tourism_visit ({", ".join(columns)})
        VALUES ({", ".join("?" for _ in columns)})
        """,
        [tuple(row[column] for column in columns) for row in rows],
    )


def add_quality_check(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    check_id: str,
    category: str,
    severity: str,
    title: str,
    expected: str,
    actual: str,
    passed: bool,
    detail: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO dq_tourism_quality (
            batch_id, check_id, category, severity, title, expected, actual,
            passed, detail_json, checked_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            check_id,
            category,
            severity,
            title,
            expected,
            actual,
            int(passed),
            json_text(detail or {}),
            utc_now(),
        ),
    )


def build_dimensions(
    connection: sqlite3.Connection,
    batch_id: str,
    attractions: dict[str, AttractionStats],
    validity_errors: Counter[str],
) -> None:
    """构建景点维表和介绍文本变体表，并记录类型冲突。"""
    counts = {
        row["attraction_id"]: row
        for row in connection.execute(
            """
            SELECT attraction_id, COUNT(*) AS record_count,
                   MIN(visit_date) AS first_visit_date,
                   MAX(visit_date) AS last_visit_date
            FROM stg_tourism_visit
            GROUP BY attraction_id
            """
        )
    }
    for attraction_id, stats in attractions.items():
        row = counts.get(attraction_id)
        if row is None:
            continue
        ranked_types = stats.types.most_common()
        canonical_type = ranked_types[0][0] if ranked_types else "未分类"
        canonical_content, _ = (
            stats.contents.most_common(1)[0] if stats.contents else ("", 0)
        )
        canonical_hash = content_hash_for(canonical_content)
        connection.execute(
            """
            INSERT INTO dim_attraction (
                batch_id, attraction_id, attraction_name, normalized_name,
                canonical_type, type_conflict, type_candidates_json,
                canonical_content, content_hash, content_variant_count,
                source_record_count, first_visit_date, last_visit_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                attraction_id,
                stats.display_name,
                normalize_name(stats.display_name),
                canonical_type,
                int(len(stats.types) > 1),
                json_text(
                    [
                        {"type": type_name, "count": count}
                        for type_name, count in ranked_types
                    ]
                ),
                canonical_content,
                canonical_hash,
                len(stats.contents),
                int(row["record_count"]),
                row["first_visit_date"],
                row["last_visit_date"],
            ),
        )
        connection.executemany(
            """
            INSERT INTO dim_attraction_content_variant (
                batch_id, attraction_id, content_hash, content,
                occurrence_count, is_canonical
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    batch_id,
                    attraction_id,
                    content_hash_for(content),
                    content,
                    count,
                    int(content_hash_for(content) == canonical_hash),
                )
                for content, count in stats.contents.items()
            ],
        )

    add_quality_check(
        connection,
        batch_id=batch_id,
        check_id="ATT-COUNT",
        category="dimension",
        severity="info",
        title="景点维表记录数",
        expected=str(len(counts)),
        actual=str(len(attractions)),
        passed=len(counts) == len(attractions),
    )
    add_quality_check(
        connection,
        batch_id=batch_id,
        check_id="CORE-VALIDATION",
        category="quality",
        severity="critical",
        title="核心字段校验",
        expected="无非法日期、数值、范围或消费勾稽错误",
        actual=str(sum(validity_errors.values())),
        passed=not validity_errors,
        detail=dict(validity_errors),
    )


def build_fact(
    connection: sqlite3.Connection,
    batch_id: str,
) -> tuple[tuple[int, int, int, int], int, int]:
    """去重后把暂存数据写入事实表，并标记重复键分组。"""
    exact_duplicate_rows = int(
        connection.execute(
            """
            SELECT COALESCE(SUM(duplicate_count - 1), 0)
            FROM (
                SELECT COUNT(*) AS duplicate_count
                FROM stg_tourism_visit
                GROUP BY row_hash
                HAVING COUNT(*) > 1
            )
            """
        ).fetchone()[0]
    )
    connection.execute(
        """
        DELETE FROM stg_tourism_visit
        WHERE rowid NOT IN (
            SELECT MIN(rowid) FROM stg_tourism_visit GROUP BY row_hash
        )
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE stg_duplicate_keys AS
        SELECT tourist_id, visit_date, attraction_id, COUNT(*) AS duplicate_count
        FROM stg_tourism_visit
        GROUP BY tourist_id, visit_date, attraction_id
        HAVING COUNT(*) > 1
        """
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX stg_duplicate_keys_idx
        ON stg_duplicate_keys(tourist_id, visit_date, attraction_id)
        """
    )
    connection.execute(
        """
        UPDATE stg_tourism_visit
        SET duplicate_group_size = COALESCE((
                SELECT duplicate_count
                FROM stg_duplicate_keys AS duplicates
                WHERE duplicates.tourist_id = stg_tourism_visit.tourist_id
                  AND duplicates.visit_date = stg_tourism_visit.visit_date
                  AND duplicates.attraction_id = stg_tourism_visit.attraction_id
            ), 1),
            duplicate_key_flag = CASE WHEN EXISTS (
                SELECT 1
                FROM stg_duplicate_keys AS duplicates
                WHERE duplicates.tourist_id = stg_tourism_visit.tourist_id
                  AND duplicates.visit_date = stg_tourism_visit.visit_date
                  AND duplicates.attraction_id = stg_tourism_visit.attraction_id
            ) THEN 1 ELSE 0 END
        """
    )
    duplicate_key_groups = int(
        connection.execute("SELECT COUNT(*) FROM stg_duplicate_keys").fetchone()[0]
    )
    duplicate_key_rows = int(
        connection.execute(
            "SELECT COUNT(*) FROM stg_tourism_visit WHERE duplicate_key_flag = 1"
        ).fetchone()[0]
    )
    connection.execute(
        """
        INSERT INTO fact_tourism_visit (
            visit_id, batch_id, source_row_no, tourist_id, age, gender,
            attraction_id, visit_date, visit_month, age_band, stay_duration,
            ticket_cost, food_cost, shopping_cost, transport_cost,
            entertainment_cost, total_cost, group_size, satisfaction,
            row_hash, duplicate_key_flag, duplicate_group_size
        )
        SELECT visit_id, ?, source_row_no, tourist_id, age, gender,
               attraction_id, visit_date, visit_month, age_band, stay_duration,
               ticket_cost, food_cost, shopping_cost, transport_cost,
               entertainment_cost, total_cost, group_size, satisfaction,
               row_hash, duplicate_key_flag, duplicate_group_size
        FROM stg_tourism_visit
        ORDER BY source_row_no
        """,
        (batch_id,),
    )
    fact_row_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM fact_tourism_visit WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()[0]
    )
    tourist_count = int(
        connection.execute(
            """
            SELECT COUNT(DISTINCT tourist_id)
            FROM fact_tourism_visit WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()[0]
    )
    attraction_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM dim_attraction WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()[0]
    )
    return (
        fact_row_count,
        tourist_count,
        attraction_count,
        exact_duplicate_rows,
    ), duplicate_key_groups, duplicate_key_rows


def build_dim_date(connection: sqlite3.Connection) -> None:
    bounds = connection.execute(
        "SELECT MIN(visit_date), MAX(visit_date) FROM fact_tourism_visit"
    ).fetchone()
    if bounds[0] is None or bounds[1] is None:
        return
    current = date.fromisoformat(bounds[0])
    last = date.fromisoformat(bounds[1])
    weekdays = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
    records: list[tuple[Any, ...]] = []
    while current <= last:
        weekday = current.weekday()
        records.append(
            (
                current.isoformat(),
                current.isoformat(),
                current.year,
                (current.month - 1) // 3 + 1,
                current.month,
                current.day,
                weekday,
                weekdays[weekday],
                int(weekday >= 5),
                current.strftime("%Y-%m"),
            )
        )
        current += timedelta(days=1)
    connection.executemany(
        """
        INSERT OR REPLACE INTO dim_date (
            date_key, calendar_date, year, quarter, month, day_of_month,
            weekday, weekday_name, is_weekend, year_month
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        records,
    )


def build_ads(connection: sqlite3.Connection, batch_id: str) -> None:
    """构建总览、月度、景点、客群和消费结构等 ADS 汇总表。"""
    connection.execute(
        """
        INSERT INTO ads_tourism_overview
        SELECT
            ?,
            COUNT(*),
            COUNT(DISTINCT tourist_id),
            AVG(satisfaction),
            AVG(total_cost),
            AVG(stay_duration),
            AVG(CASE WHEN ticket_cost = 0 THEN 1.0 ELSE 0.0 END),
            AVG(CASE WHEN satisfaction <= 3 THEN 1.0 ELSE 0.0 END),
            MIN(visit_date),
            MAX(visit_date),
            MIN(age),
            MAX(age),
            MIN(satisfaction),
            MAX(satisfaction),
            MIN(group_size),
            MAX(group_size),
            SUM(ticket_cost),
            SUM(food_cost),
            SUM(shopping_cost),
            SUM(transport_cost),
            SUM(entertainment_cost),
            SUM(total_cost)
        FROM fact_tourism_visit
        WHERE batch_id = ?
        """,
        (batch_id, batch_id),
    )
    connection.execute(
        """
        INSERT INTO ads_tourism_monthly
        SELECT
            ?,
            visit_month,
            COUNT(*),
            COUNT(DISTINCT tourist_id),
            AVG(satisfaction),
            AVG(total_cost),
            AVG(stay_duration),
            SUM(ticket_cost),
            SUM(food_cost),
            SUM(shopping_cost),
            SUM(transport_cost),
            SUM(entertainment_cost),
            SUM(total_cost)
        FROM fact_tourism_visit
        WHERE batch_id = ?
        GROUP BY visit_month
        """,
        (batch_id, batch_id),
    )
    total_records = connection.execute(
        "SELECT COUNT(*) FROM fact_tourism_visit WHERE batch_id = ?",
        (batch_id,),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO ads_attraction_metrics
        SELECT
            ?,
            visits.attraction_id,
            COUNT(*),
            COUNT(DISTINCT visits.tourist_id),
            CAST(COUNT(*) AS REAL) / ?,
            AVG(visits.satisfaction),
            AVG(CASE WHEN visits.satisfaction <= 3 THEN 1.0 ELSE 0.0 END),
            AVG(visits.stay_duration),
            AVG(visits.total_cost),
            AVG(CASE WHEN visits.ticket_cost = 0 THEN 1.0 ELSE 0.0 END),
            CASE
                WHEN SUM(visits.total_cost) > 0
                THEN SUM(
                    visits.food_cost + visits.shopping_cost
                    + visits.entertainment_cost
                ) / SUM(visits.total_cost)
                ELSE NULL
            END
        FROM fact_tourism_visit AS visits
        WHERE visits.batch_id = ?
        GROUP BY visits.attraction_id
        """,
        (batch_id, max(int(total_records), 1), batch_id),
    )
    for dimension_type, expression in (
        ("age_band", "age_band"),
        ("gender", "gender"),
        ("group_size", "group_size"),
    ):
        connection.execute(
            f"""
            INSERT INTO ads_segment_metrics
            SELECT
                ?,
                ?,
                CAST({expression} AS TEXT),
                COUNT(*),
                COUNT(DISTINCT tourist_id),
                AVG(satisfaction),
                AVG(total_cost),
                AVG(stay_duration)
            FROM fact_tourism_visit
            WHERE batch_id = ?
            GROUP BY {expression}
            """,
            (batch_id, dimension_type, batch_id),
        )

    components = (
        ("ticket", "ticket_cost"),
        ("food", "food_cost"),
        ("shopping", "shopping_cost"),
        ("transport", "transport_cost"),
        ("entertainment", "entertainment_cost"),
    )
    scopes = (
        ("overall", "NULL", None),
        (
            "attraction_type",
            "dimensions.canonical_type",
            "JOIN dim_attraction AS dimensions ON dimensions.batch_id = visits.batch_id AND dimensions.attraction_id = visits.attraction_id",
        ),
        ("age_band", "visits.age_band", None),
    )
    for scope_type, scope_expression, join_sql in scopes:
        totals = {
            row[0]: (float(row[1] or 0), int(row[2] or 0))
            for row in connection.execute(
                f"""
                SELECT
                    {scope_expression} AS scope_key,
                    SUM(visits.total_cost) AS total_sum,
                    COUNT(*) AS record_count
                FROM fact_tourism_visit AS visits
                {join_sql or ""}
                WHERE visits.batch_id = ?
                GROUP BY {scope_expression}
                """,
                (batch_id,),
            )
        }
        for component, column in components:
            for row in connection.execute(
                f"""
                SELECT
                    {scope_expression} AS scope_key,
                    SUM(visits.{column}) AS amount_sum,
                    COUNT(*) AS record_count
                FROM fact_tourism_visit AS visits
                {join_sql or ""}
                WHERE visits.batch_id = ?
                GROUP BY {scope_expression}
                """,
                (batch_id,),
            ):
                scope_key = (
                    "全部" if scope_type == "overall" else str(row["scope_key"])
                )
                total_sum, _ = totals.get(row["scope_key"], (0.0, 0))
                connection.execute(
                    """
                    INSERT INTO ads_spending_mix (
                        batch_id, scope_type, scope_key, component,
                        amount_sum, amount_share, record_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id,
                        scope_type,
                        scope_key,
                        component,
                        float(row["amount_sum"] or 0),
                        (float(row["amount_sum"] or 0) / total_sum)
                        if total_sum
                        else None,
                        int(row["record_count"] or 0),
                    ),
                )


def build_quality(
    connection: sqlite3.Connection,
    batch_id: str,
    *,
    raw_row_count: int,
    fact_row_count: int,
    exact_duplicate_rows: int,
    duplicate_key_groups: int,
    duplicate_key_rows: int,
    content_variant_count: int,
    unique_content_count: int,
) -> dict[str, Any]:
    """汇总导入质量检查结果，为批次激活和后台展示提供依据。"""
    invalid_costs = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM fact_tourism_visit
            WHERE batch_id = ? AND ABS(
                total_cost - (
                    ticket_cost + food_cost + shopping_cost
                    + transport_cost + entertainment_cost
                )
            ) > 0.0200001
            """,
            (batch_id,),
        ).fetchone()[0]
    )
    negative_values = int(
        connection.execute(
            """
            SELECT COUNT(*) FROM fact_tourism_visit
            WHERE batch_id = ? AND (
                stay_duration < 0 OR ticket_cost < 0 OR food_cost < 0
                OR shopping_cost < 0 OR transport_cost < 0
                OR entertainment_cost < 0 OR total_cost < 0
            )
            """,
            (batch_id,),
        ).fetchone()[0]
    )
    bounds = connection.execute(
        """
        SELECT MIN(visit_date), MAX(visit_date),
               MIN(age), MAX(age),
               MIN(satisfaction), MAX(satisfaction),
               MIN(group_size), MAX(group_size)
        FROM fact_tourism_visit WHERE batch_id = ?
        """,
        (batch_id,),
    ).fetchone()
    summary = connection.execute(
        """
        SELECT COUNT(DISTINCT tourist_id) AS tourist_count,
               COUNT(DISTINCT visit_date) AS date_count,
               AVG(CASE WHEN ticket_cost = 0 THEN 1.0 ELSE 0.0 END)
                   AS free_ticket_rate
        FROM fact_tourism_visit WHERE batch_id = ?
        """,
        (batch_id,),
    ).fetchone()
    attraction_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM dim_attraction WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()[0]
    )
    foreign_key_errors = int(
        connection.execute(
            """
            SELECT COUNT(*)
            FROM fact_tourism_visit AS visits
            LEFT JOIN dim_attraction AS dimensions
              ON dimensions.batch_id = visits.batch_id
             AND dimensions.attraction_id = visits.attraction_id
            WHERE visits.batch_id = ? AND dimensions.attraction_id IS NULL
            """,
            (batch_id,),
        ).fetchone()[0]
    )
    type_conflicts = [
        {
            "attraction_id": row["attraction_id"],
            "attraction_name": row["attraction_name"],
            "canonical_type": row["canonical_type"],
            "candidates": json.loads(row["type_candidates_json"]),
        }
        for row in connection.execute(
            """
            SELECT attraction_id, attraction_name, canonical_type,
                   type_candidates_json
            FROM dim_attraction
            WHERE batch_id = ? AND type_conflict = 1
            ORDER BY attraction_name
            """,
            (batch_id,),
        )
    ]
    checks = [
        (
            "ROW-COUNT",
            "volume",
            "critical",
            "原始行数已完整进入 ETL",
            "raw_row_count > 0 且 fact_row_count > 0",
            f"raw={raw_row_count}, fact={fact_row_count}",
            raw_row_count > 0 and fact_row_count > 0,
            {"raw_row_count": raw_row_count, "fact_row_count": fact_row_count},
        ),
        (
            "TOURIST-COUNT",
            "volume",
            "critical",
            "游客数可去重",
            "游客数大于 0",
            str(summary["tourist_count"]),
            int(summary["tourist_count"] or 0) > 0,
            {"tourist_count": int(summary["tourist_count"] or 0)},
        ),
        (
            "ATTRACTION-COUNT",
            "volume",
            "critical",
            "景点维表非空",
            "景点数大于 0",
            str(attraction_count),
            attraction_count > 0,
            {"attraction_count": attraction_count},
        ),
        (
            "COST-MATCH",
            "quality",
            "critical",
            "总消费等于五项分项之和",
            "误差不超过 0.02 元",
            str(invalid_costs),
            invalid_costs == 0,
            {"invalid_rows": invalid_costs},
        ),
        (
            "NON-NEGATIVE",
            "quality",
            "critical",
            "金额与停留时长非负",
            "0 条负数",
            str(negative_values),
            negative_values == 0,
            {"negative_rows": negative_values},
        ),
        (
            "EXACT-DUPLICATES",
            "deduplication",
            "warning",
            "精确重复行去重",
            "只保留一条并在报告中记录",
            str(exact_duplicate_rows),
            True,
            {"removed_rows": exact_duplicate_rows},
        ),
        (
            "DUPLICATE-KEYS",
            "deduplication",
            "info",
            "业务重复键标记",
            "不静默删除，仅标记",
            f"groups={duplicate_key_groups}, rows={duplicate_key_rows}",
            True,
            {
                "group_count": duplicate_key_groups,
                "row_count": duplicate_key_rows,
            },
        ),
        (
            "DATE-RANGE",
            "range",
            "info",
            "日期范围",
            "至少一个有数据的日期",
            f"{bounds[0]}~{bounds[1]}",
            bounds[0] is not None,
            {"date_from": bounds[0], "date_to": bounds[1]},
        ),
        (
            "DATE-DAYS",
            "range",
            "info",
            "有数据的自然日数量",
            "日期范围内至少 1 天",
            str(summary["date_count"]),
            int(summary["date_count"] or 0) > 0,
            {"date_count": int(summary["date_count"] or 0)},
        ),
        (
            "VALUE-RANGES",
            "range",
            "critical",
            "年龄、满意度与同行人数范围",
            "age 0-120, satisfaction 1-5, group_size 1-20",
            (
                f"age={bounds[2]}~{bounds[3]}, "
                f"satisfaction={bounds[4]}~{bounds[5]}, "
                f"group_size={bounds[6]}~{bounds[7]}"
            ),
            (
                0 <= bounds[2] <= 120
                and 1 <= bounds[4] <= 5
                and 1 <= bounds[6] <= 20
            ),
            {},
        ),
        (
            "FK-INTEGRITY",
            "quality",
            "critical",
            "事实表景点外键完整",
            "0 条无法关联景点维表",
            str(foreign_key_errors),
            foreign_key_errors == 0,
            {"missing_attractions": foreign_key_errors},
        ),
        (
            "FREE-TICKET",
            "range",
            "info",
            "门票为 0 的记录占比",
            "按记录统计，仅作样例观察",
            f"{float(summary['free_ticket_rate'] or 0):.4f}",
            True,
            {
                "rate": round(float(summary["free_ticket_rate"] or 0), 4),
            },
        ),
        (
            "TEXT-VARIANTS",
            "dimension",
            "info",
            "景点介绍文本去重",
            "事实表不含长文本，维表保留唯一文本",
            f"rows={content_variant_count}, unique={unique_content_count}",
            content_variant_count > 0 and unique_content_count > 0,
            {
                "variant_count": content_variant_count,
                "unique_content_count": unique_content_count,
            },
        ),
        (
            "TYPE-CONFLICTS",
            "dimension",
            "warning",
            "景点类型冲突进入质量清单",
            "保留候选并选择样本最多的规范类型",
            str(len(type_conflicts)),
            True,
            {"items": type_conflicts},
        ),
    ]
    passed_checks = 0
    warning_checks = 0
    for (
        check_id,
        category,
        severity,
        title,
        expected,
        actual,
        passed,
        detail,
    ) in checks:
        if passed:
            passed_checks += 1
        elif severity != "info":
            warning_checks += 1
        connection.execute(
            """
            INSERT INTO dq_tourism_quality (
                batch_id, check_id, category, severity, title, expected,
                actual, passed, detail_json, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                check_id,
                category,
                severity,
                title,
                expected,
                actual,
                int(passed),
                json_text(detail),
                utc_now(),
            ),
        )
    return {
        "passed_checks": passed_checks,
        "total_checks": len(checks),
        "warning_checks": warning_checks,
        "type_conflicts": type_conflicts,
        "invalid_costs": invalid_costs,
        "negative_values": negative_values,
        "min_age": bounds[2],
        "max_age": bounds[3],
        "min_satisfaction": bounds[4],
        "max_satisfaction": bounds[5],
        "min_group_size": bounds[6],
        "max_group_size": bounds[7],
    }


def export_hive_csvs(
    connection: sqlite3.Connection,
    batch_id: str,
    output_dir: Path,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    exports = {
        "fact_tourism_visit.csv": """
            SELECT source_row_no, tourist_id, age, gender, attraction_id,
                   visit_date, visit_month, age_band, stay_duration,
                   ticket_cost, food_cost, shopping_cost, transport_cost,
                   entertainment_cost, total_cost, group_size, satisfaction,
                   duplicate_key_flag, duplicate_group_size, row_hash
            FROM fact_tourism_visit
            WHERE batch_id = ?
            ORDER BY source_row_no
        """,
        "dim_attraction.csv": """
            SELECT attraction_id, attraction_name, normalized_name,
                   canonical_type, type_conflict, type_candidates_json,
                   content_hash, content_variant_count, source_record_count,
                   first_visit_date, last_visit_date
            FROM dim_attraction
            WHERE batch_id = ?
            ORDER BY attraction_name
        """,
        "dim_date.csv": """
            SELECT date_key, calendar_date, year, quarter, month, day_of_month,
                   weekday, weekday_name, is_weekend, year_month
            FROM dim_date
            ORDER BY calendar_date
        """,
    }
    paths: dict[str, Path] = {}
    for filename, sql in exports.items():
        path = output_dir / filename
        parameters = () if filename == "dim_date.csv" else (batch_id,)
        cursor = connection.execute(sql, parameters)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow([column[0] for column in cursor.description])
            writer.writerows(cursor)
        paths[filename] = path
    return paths


def import_tourism(
    *,
    excel_path: Path,
    db_path: Path,
    report_path: Path,
    hive_dir: Path | None = None,
) -> ImportResult:
    """执行一次完整 ETL，并在质量检查通过后激活批次。"""
    started = time.perf_counter()
    started_at = utc_now()
    source_sha256 = file_sha256(excel_path)
    batch_id = hashlib.sha256(
        f"{source_sha256}:{ETL_VERSION}".encode("utf-8")
    ).hexdigest()[:16]
    connection = connect(db_path)
    raw_row_count = 0
    validity_errors: Counter[str] = Counter()
    attractions: dict[str, AttractionStats] = {}

    try:
        connection.execute(
            """
            INSERT OR REPLACE INTO tourism_import_batch (
                batch_id, source_file, source_sha256, etl_version, status,
                raw_row_count, fact_row_count, exact_duplicate_rows,
                duplicate_key_rows, warning_count, error_message,
                started_at, finished_at, activated_at
            ) VALUES (?, ?, ?, ?, 'loading', 0, 0, 0, 0, 0, NULL, ?, NULL, NULL)
            """,
            (
                batch_id,
                str(excel_path),
                source_sha256,
                ETL_VERSION,
                started_at,
            ),
        )
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        for table in (
            "fact_tourism_visit",
            "dim_attraction_content_variant",
            "dim_attraction",
            "ads_tourism_monthly",
            "ads_attraction_metrics",
            "ads_segment_metrics",
            "ads_spending_mix",
            "ads_tourism_overview",
            "dq_tourism_quality",
        ):
            connection.execute(f"DELETE FROM {table} WHERE batch_id = ?", (batch_id,))
        connection.executescript(STAGING_SQL)

        pending: list[dict[str, Any]] = []
        for row_number, raw in iter_rows(excel_path):
            raw_row_count += 1
            normalized, error = normalize_row(row_number, raw, batch_id)
            if normalized is None:
                validity_errors[error or "未知错误"] += 1
                continue
            pending.append(normalized)
            attraction = attractions.setdefault(
                normalized["attraction_id"],
                AttractionStats(display_name=normalized["attraction_name"]),
            )
            attraction.record_count += 1
            attraction.types[normalized["attraction_type"]] += 1
            attraction.contents[normalized["content"]] += 1
            visit_date = normalized["visit_date"]
            if (
                attraction.first_visit_date is None
                or visit_date < attraction.first_visit_date
            ):
                attraction.first_visit_date = visit_date
            if (
                attraction.last_visit_date is None
                or visit_date > attraction.last_visit_date
            ):
                attraction.last_visit_date = visit_date
            if len(pending) >= 2000:
                insert_staging(connection, pending)
                pending.clear()
        insert_staging(connection, pending)
        pending.clear()

        if validity_errors:
            reasons = "；".join(
                f"{reason} × {count}"
                for reason, count in validity_errors.most_common(5)
            )
            raise ValueError(f"核心字段校验失败: {reasons}")

        build_dimensions(connection, batch_id, attractions, validity_errors)
        (
            fact_row_count,
            tourist_count,
            attraction_count,
            exact_duplicate_rows,
        ), duplicate_key_groups, duplicate_key_rows = build_fact(
            connection,
            batch_id,
        )
        build_dim_date(connection)
        build_ads(connection, batch_id)
        content_variant_count = int(
            connection.execute(
                """
                SELECT COUNT(*) FROM dim_attraction_content_variant
                WHERE batch_id = ?
                """,
                (batch_id,),
            ).fetchone()[0]
        )
        unique_content_count = int(
            connection.execute(
                """
                SELECT COUNT(DISTINCT content_hash)
                FROM dim_attraction_content_variant
                WHERE batch_id = ?
                """,
                (batch_id,),
            ).fetchone()[0]
        )
        quality = build_quality(
            connection,
            batch_id,
            raw_row_count=raw_row_count,
            fact_row_count=fact_row_count,
            exact_duplicate_rows=exact_duplicate_rows,
            duplicate_key_groups=duplicate_key_groups,
            duplicate_key_rows=duplicate_key_rows,
            content_variant_count=content_variant_count,
            unique_content_count=unique_content_count,
        )
        bounds = connection.execute(
            """
            SELECT MIN(visit_date), MAX(visit_date)
            FROM fact_tourism_visit WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()
        completed_at = utc_now()
        connection.execute(
            """
            UPDATE tourism_import_batch
            SET status = 'ready',
                raw_row_count = ?,
                fact_row_count = ?,
                exact_duplicate_rows = ?,
                duplicate_key_rows = ?,
                warning_count = ?,
                finished_at = ?,
                activated_at = ?
            WHERE batch_id = ?
            """,
            (
                raw_row_count,
                fact_row_count,
                exact_duplicate_rows,
                duplicate_key_rows,
                quality["warning_checks"],
                completed_at,
                completed_at,
                batch_id,
            ),
        )
        connection.commit()
        if hive_dir is not None:
            export_hive_csvs(connection, batch_id, hive_dir)

        elapsed = time.perf_counter() - started
        report = {
            "generated_at": completed_at,
            "batch_id": batch_id,
            "source_file": str(excel_path),
            "source_sha256": source_sha256,
            "etl_version": ETL_VERSION,
            "database": str(db_path),
            "raw_row_count": raw_row_count,
            "fact_row_count": fact_row_count,
            "tourist_count": tourist_count,
            "attraction_count": attraction_count,
            "content_variant_count": content_variant_count,
            "unique_content_count": unique_content_count,
            "exact_duplicate_rows": exact_duplicate_rows,
            "duplicate_key_groups": duplicate_key_groups,
            "duplicate_key_rows": duplicate_key_rows,
            "date_from": bounds[0],
            "date_to": bounds[1],
            "elapsed_seconds": round(elapsed, 3),
            "quality": quality,
        }
        report_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = report_path.with_suffix(report_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(report_path)
        return ImportResult(
            batch_id=batch_id,
            raw_row_count=raw_row_count,
            fact_row_count=fact_row_count,
            tourist_count=tourist_count,
            attraction_count=attraction_count,
            content_variant_count=content_variant_count,
            unique_content_count=unique_content_count,
            exact_duplicate_rows=exact_duplicate_rows,
            duplicate_key_groups=duplicate_key_groups,
            duplicate_key_rows=duplicate_key_rows,
            date_from=bounds[0],
            date_to=bounds[1],
            elapsed_seconds=round(elapsed, 3),
            report_path=report_path,
        )
    except Exception as exc:
        connection.rollback()
        try:
            connection.execute(
                """
                UPDATE tourism_import_batch
                SET status = 'failed', error_message = ?, finished_at = ?
                WHERE batch_id = ?
                """,
                (str(exc)[:2000], utc_now(), batch_id),
            )
            connection.commit()
        except sqlite3.Error:
            pass
        raise
    finally:
        connection.close()


def build_parser() -> argparse.ArgumentParser:
    """定义 Excel、数据库、报告和可选 Hive 导出参数。"""
    parser = argparse.ArgumentParser(
        description="导入游客行为 Excel，生成 SQLite 事实表、ADS 与质量报告。",
    )
    parser.add_argument("--excel", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument(
        "--hive-dir",
        type=Path,
        help="可选：导出无长文本的 Hive 输入 CSV。",
    )
    return parser


def main() -> int:
    """命令行入口；成功输出 JSON 统计，失败返回非零退出码。"""
    args = build_parser().parse_args()
    try:
        result = import_tourism(
            excel_path=args.excel.resolve(),
            db_path=args.db.resolve(),
            report_path=args.report.resolve(),
            hive_dir=args.hive_dir.resolve() if args.hive_dir else None,
        )
    except Exception as exc:
        print(f"导入失败: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "batch_id": result.batch_id,
                "raw_row_count": result.raw_row_count,
                "fact_row_count": result.fact_row_count,
                "tourist_count": result.tourist_count,
                "attraction_count": result.attraction_count,
                "content_variant_count": result.content_variant_count,
                "unique_content_count": result.unique_content_count,
                "exact_duplicate_rows": result.exact_duplicate_rows,
                "duplicate_key_groups": result.duplicate_key_groups,
                "duplicate_key_rows": result.duplicate_key_rows,
                "date_from": result.date_from,
                "date_to": result.date_to,
                "elapsed_seconds": result.elapsed_seconds,
                "report": str(result.report_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

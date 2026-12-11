"""游客运营分析的只读查询服务。

该服务连接独立的 tourism-analysis.db，只读取最新 ready 批次，并基于事实表、
景点维表和 ADS 汇总层生成 KPI、趋势、客群、消费和质量报告。所有响应都带
is_sample=true 与样本量，避免历史样例数据被误认为实时经营数据。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings


SOURCE = "tourism_sample_db"
COMPONENTS = (
    ("ticket", "ticket_cost", "门票"),
    ("food", "food_cost", "餐饮"),
    ("shopping", "shopping_cost", "购物"),
    ("transport", "transport_cost", "交通"),
    ("entertainment", "entertainment_cost", "娱乐"),
)
INTEREST_TYPES = {
    "历史文化": {"历史文化", "博物馆与展馆", "现代地标"},
    "建筑艺术": {"历史文化", "现代地标", "博物馆与展馆"},
    "自然风光": {"自然公园", "风景名胜与休闲度假", "动植物园与水族馆"},
    "亲子娱乐": {"主题乐园", "动植物园与水族馆", "自然公园"},
    "休闲度假": {"风景名胜与休闲度假", "古镇水乡", "主题乐园"},
}


@dataclass(frozen=True)
class TourismFilters:
    """游客分析页面的统一筛选条件。"""

    date_from: str | None = None
    date_to: str | None = None
    attraction_id: str | None = None
    attraction_type: str | None = None
    age_band: str | None = None
    gender: str | None = None
    group_size: int | None = None

    def validate(self) -> None:
        """校验日期格式、日期区间和同行人数范围。"""
        for label, value in (
            ("date_from", self.date_from),
            ("date_to", self.date_to),
        ):
            if value:
                try:
                    date.fromisoformat(value)
                except ValueError as exc:
                    raise ValueError(f"{label} 必须是 YYYY-MM-DD") from exc
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from 不能晚于 date_to")
        if self.group_size is not None and not 1 <= self.group_size <= 20:
            raise ValueError("group_size 必须在 1-20 之间")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rounded(value: Any, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _age_band_sort_key(value: str) -> tuple[int, str]:
    if value.endswith("+"):
        return (999, value)
    first = value.split("-", 1)[0]
    return (int(first) if first.isdigit() else -1, value)


def json_value(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


class TourismStore:
    """面向游客分析库的 SQLite 只读仓储。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        """以 query_only 模式打开分析库，从连接层阻止误写。"""
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        return connection

    def _table_exists(self, connection: sqlite3.Connection, name: str) -> bool:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
        return row is not None

    def _active_batch(self, connection: sqlite3.Connection) -> sqlite3.Row | None:
        """选择最近激活且状态为 ready 的导入批次。"""
        if not self._table_exists(connection, "tourism_import_batch"):
            return None
        return connection.execute(
            """
            SELECT * FROM tourism_import_batch
            WHERE status = 'ready'
            ORDER BY activated_at DESC, finished_at DESC
            LIMIT 1
            """
        ).fetchone()

    def _period(
        self,
        connection: sqlite3.Connection,
        batch_id: str,
    ) -> tuple[str | None, str | None]:
        overview = self._overview_row(connection, batch_id)
        if overview is not None:
            return (
                overview["min_visit_date"],
                overview["max_visit_date"],
            )
        row = connection.execute(
            """
            SELECT MIN(visit_date), MAX(visit_date)
            FROM fact_tourism_visit WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()
        return (row[0], row[1]) if row else (None, None)

    def _overview_row(
        self,
        connection: sqlite3.Connection,
        batch_id: str,
    ) -> sqlite3.Row | None:
        if not self._table_exists(connection, "ads_tourism_overview"):
            return None
        return connection.execute(
            "SELECT * FROM ads_tourism_overview WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()

    @staticmethod
    def _has_filters(filters: TourismFilters) -> bool:
        return filters != TourismFilters()

    def _empty(self, warning: str) -> dict[str, Any]:
        return {
            "source": SOURCE,
            "is_sample": True,
            "data_basis": "historical_sample",
            "generated_at": utc_now(),
            "data_period": None,
            "record_count": 0,
            "tourist_count": 0,
            "sample_sufficient": False,
            "warning": warning,
        }

    def _empty_quality(self, warning: str) -> dict[str, Any]:
        return {
            **self._empty(warning),
            "status": "missing",
            "elapsed": {"started_at": None, "finished_at": None},
            "counts": {
                "raw_row_count": 0,
                "fact_row_count": 0,
                "tourist_count": 0,
                "attraction_count": 0,
                "variants": 0,
                "unique_contents": 0,
                "duplicate_key_rows": 0,
                "duplicate_key_groups": 0,
                "type_conflicts": 0,
                "warning_count": 0,
            },
            "checks": [],
            "type_conflicts": [],
        }

    def _scope(
        self,
        batch_id: str,
        filters: TourismFilters,
    ) -> tuple[str, list[Any]]:
        """生成带参数占位符的筛选 SQL 片段，避免拼接用户输入。"""
        clauses = ["v.batch_id = ?"]
        parameters: list[Any] = [batch_id]
        if filters.date_from:
            clauses.append("v.visit_date >= ?")
            parameters.append(filters.date_from)
        if filters.date_to:
            clauses.append("v.visit_date <= ?")
            parameters.append(filters.date_to)
        if filters.attraction_id:
            clauses.append("v.attraction_id = ?")
            parameters.append(filters.attraction_id)
        if filters.attraction_type:
            clauses.append("d.canonical_type = ?")
            parameters.append(filters.attraction_type)
        if filters.age_band:
            clauses.append("v.age_band = ?")
            parameters.append(filters.age_band)
        if filters.gender:
            clauses.append("v.gender = ?")
            parameters.append(filters.gender)
        if filters.group_size is not None:
            clauses.append("v.group_size = ?")
            parameters.append(filters.group_size)
        return " AND ".join(clauses), parameters

    def _envelope(
        self,
        connection: sqlite3.Connection,
        batch: sqlite3.Row,
        *,
        record_count: int,
        tourist_count: int,
        warning: str | None = None,
    ) -> dict[str, Any]:
        """为所有分析响应补充来源、样例标识、时间范围和样本量警告。"""
        date_from, date_to = self._period(connection, batch["batch_id"])
        effective_warning = warning
        if effective_warning is None and record_count == 0:
            effective_warning = "当前筛选没有匹配记录。"
        elif effective_warning is None and record_count < 30:
            effective_warning = "当前筛选样本少于 30 条，均值仅供参考。"
        return {
            "source": SOURCE,
            "is_sample": True,
            "data_basis": "historical_sample",
            "generated_at": utc_now(),
            "data_period": f"{date_from}~{date_to}" if date_from else None,
            "batch_id": batch["batch_id"],
            "raw_row_count": int(batch["raw_row_count"] or 0),
            "fact_row_count": int(batch["fact_row_count"] or 0),
            "record_count": int(record_count),
            "tourist_count": int(tourist_count),
            "sample_sufficient": int(record_count) >= 30,
            "warning": effective_warning,
        }

    def meta(self) -> dict[str, Any]:
        """返回页面筛选项和可用日期范围。"""
        if not self.path.exists():
            return self._empty("尚未导入游客行为数据。")
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return self._empty("尚未完成游客行为数据导入。")
            overview = self._overview_row(connection, batch["batch_id"])
            date_from, date_to = (
                (overview["min_visit_date"], overview["max_visit_date"])
                if overview is not None
                else self._period(connection, batch["batch_id"])
            )
            attractions = [
                {
                    "attraction_id": row["attraction_id"],
                    "attraction_name": row["attraction_name"],
                    "attraction_type": row["canonical_type"],
                    "record_count": int(row["record_count"] or 0),
                    "type_conflict": bool(row["type_conflict"]),
                }
                for row in connection.execute(
                    """
                    SELECT d.attraction_id, d.attraction_name, d.canonical_type,
                           d.type_conflict, a.record_count
                    FROM dim_attraction AS d
                    LEFT JOIN ads_attraction_metrics AS a
                      ON a.batch_id = d.batch_id
                     AND a.attraction_id = d.attraction_id
                    WHERE d.batch_id = ?
                    ORDER BY d.attraction_name
                    """,
                    (batch["batch_id"],),
                )
            ]
            types = [
                row[0]
                for row in connection.execute(
                    """
                    SELECT canonical_type, COUNT(*) AS n
                    FROM dim_attraction
                    WHERE batch_id = ?
                    GROUP BY canonical_type
                    ORDER BY n DESC, canonical_type
                    """,
                    (batch["batch_id"],),
                )
            ]
            if overview is not None:
                bounds = (
                    overview["min_age"],
                    overview["max_age"],
                    overview["min_satisfaction"],
                    overview["max_satisfaction"],
                    overview["min_group_size"],
                    overview["max_group_size"],
                )
                segment_rows = connection.execute(
                    """
                    SELECT dimension_type, segment_key, COUNT(*) AS n
                    FROM ads_segment_metrics
                    WHERE batch_id = ?
                    GROUP BY dimension_type, segment_key
                    """,
                    (batch["batch_id"],),
                )
                segment_by_dimension: dict[str, list[tuple[str, int]]] = {
                    "age_band": [],
                    "gender": [],
                }
                for row in segment_rows:
                    if row["dimension_type"] in segment_by_dimension:
                        segment_by_dimension[row["dimension_type"]].append(
                            (row["segment_key"], int(row["n"] or 0))
                        )
                age_bands = [
                    item[0]
                    for item in sorted(
                        segment_by_dimension["age_band"],
                        key=lambda item: _age_band_sort_key(item[0]),
                    )
                ]
                genders = [
                    item[0]
                    for item in sorted(
                        segment_by_dimension["gender"],
                        key=lambda item: item[1],
                        reverse=True,
                    )
                ]
            else:
                bounds = connection.execute(
                    """
                    SELECT MIN(age), MAX(age), MIN(satisfaction),
                           MAX(satisfaction), MIN(group_size), MAX(group_size)
                    FROM fact_tourism_visit WHERE batch_id = ?
                    """,
                    (batch["batch_id"],),
                ).fetchone()
                genders = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT gender, COUNT(*) AS n
                        FROM fact_tourism_visit
                        WHERE batch_id = ?
                        GROUP BY gender ORDER BY n DESC
                        """,
                        (batch["batch_id"],),
                    )
                ]
                age_bands = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT age_band, MIN(age) AS min_age
                        FROM fact_tourism_visit
                        WHERE batch_id = ?
                        GROUP BY age_band ORDER BY min_age
                        """,
                        (batch["batch_id"],),
                    )
                ]
            envelope = self._envelope(
                connection,
                batch,
                record_count=(
                    int(overview["record_count"] or 0)
                    if overview is not None
                    else int(batch["fact_row_count"] or 0)
                ),
                tourist_count=(
                    int(overview["tourist_count"] or 0)
                    if overview is not None
                    else connection.execute(
                        """
                        SELECT COUNT(DISTINCT tourist_id)
                        FROM fact_tourism_visit WHERE batch_id = ?
                        """,
                        (batch["batch_id"],),
                    ).fetchone()[0]
                ),
            )
            envelope.update(
                {
                    "data_period": (
                        f"{date_from}~{date_to}" if date_from else None
                    ),
                    "attractions": attractions,
                    "attraction_types": types,
                    "age_bands": age_bands,
                    "genders": genders,
                    "group_sizes": list(range(1, 6)),
                    "age_range": {"min": bounds[0], "max": bounds[1]},
                    "satisfaction_range": {"min": bounds[2], "max": bounds[3]},
                    "group_size_range": {"min": bounds[4], "max": bounds[5]},
                }
            )
            return envelope

    def overview(self, filters: TourismFilters) -> dict[str, Any]:
        """计算当前筛选范围的游客数、记录数、满意度和消费 KPI。"""
        filters.validate()
        if not self.path.exists():
            return self._empty("尚未导入游客行为数据。")
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return self._empty("尚未完成游客行为数据导入。")
            overview_row = self._overview_row(connection, batch["batch_id"])
            if overview_row is not None and not self._has_filters(filters):
                row = overview_row
            else:
                where, parameters = self._scope(batch["batch_id"], filters)
                row = connection.execute(
                    f"""
                    SELECT COUNT(*) AS record_count,
                           COUNT(DISTINCT v.tourist_id) AS tourist_count,
                           AVG(v.satisfaction) AS avg_satisfaction,
                           AVG(v.total_cost) AS avg_total_cost,
                           AVG(v.stay_duration) AS avg_stay_duration,
                           AVG(CASE WHEN v.ticket_cost = 0
                               THEN 1.0 ELSE 0.0 END) AS free_ticket_rate,
                           AVG(CASE WHEN v.satisfaction <= 3
                               THEN 1.0 ELSE 0.0 END)
                               AS low_satisfaction_rate
                    FROM fact_tourism_visit AS v
                    JOIN dim_attraction AS d
                      ON d.batch_id = v.batch_id
                     AND d.attraction_id = v.attraction_id
                    WHERE {where}
                    """,
                    parameters,
                ).fetchone()
            record_count = int(row["record_count"] or 0)
            envelope = self._envelope(
                connection,
                batch,
                record_count=record_count,
                tourist_count=int(row["tourist_count"] or 0),
                warning=(
                    "当前筛选样本少于 30 条，均值仅供参考。"
                    if 0 < record_count < 30
                    else None
                ),
            )
            envelope.update(
                {
                    "avg_satisfaction": rounded(row["avg_satisfaction"], 2),
                    "avg_total_cost": rounded(row["avg_total_cost"], 2),
                    "avg_stay_duration": rounded(row["avg_stay_duration"], 2),
                    "free_ticket_rate": rounded(row["free_ticket_rate"], 4),
                    "low_satisfaction_rate": rounded(
                        row["low_satisfaction_rate"], 4
                    ),
                }
            )
            return envelope

    def trends(
        self,
        filters: TourismFilters,
        granularity: str = "month",
    ) -> dict[str, Any]:
        """按日/月聚合客流、游客数、满意度和消费趋势。"""
        filters.validate()
        if granularity not in {"day", "month"}:
            raise ValueError("granularity 只能是 day 或 month")
        if not self.path.exists():
            return {**self._empty("尚未导入游客行为数据。"), "points": []}
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return {**self._empty("尚未完成游客行为数据导入。"), "points": []}
            overview = self._overview_row(connection, batch["batch_id"])
            if (
                overview is not None
                and not self._has_filters(filters)
                and granularity == "month"
            ):
                rows = connection.execute(
                    """
                    SELECT year_month AS period, record_count, tourist_count,
                           avg_satisfaction, avg_total_cost, avg_stay_duration
                    FROM ads_tourism_monthly
                    WHERE batch_id = ?
                    ORDER BY year_month
                    """,
                    (batch["batch_id"],),
                )
                total_records = int(overview["record_count"] or 0)
                total_tourists = int(overview["tourist_count"] or 0)
            else:
                where, parameters = self._scope(batch["batch_id"], filters)
                period_expression = (
                    "v.visit_date"
                    if granularity == "day"
                    else "v.visit_month"
                )
                rows = list(connection.execute(
                    f"""
                    SELECT {period_expression} AS period,
                           COUNT(*) AS record_count,
                           COUNT(DISTINCT v.tourist_id) AS tourist_count,
                           AVG(v.satisfaction) AS avg_satisfaction,
                           AVG(v.total_cost) AS avg_total_cost,
                           AVG(v.stay_duration) AS avg_stay_duration
                    FROM fact_tourism_visit AS v
                    JOIN dim_attraction AS d
                      ON d.batch_id = v.batch_id
                     AND d.attraction_id = v.attraction_id
                    WHERE {where}
                    GROUP BY {period_expression}
                    ORDER BY {period_expression}
                    """,
                    parameters,
                ))
                total_records = sum(
                    int(row["record_count"] or 0) for row in rows
                )
                total_tourists = connection.execute(
                    f"""
                    SELECT COUNT(DISTINCT v.tourist_id)
                    FROM fact_tourism_visit AS v
                    JOIN dim_attraction AS d
                      ON d.batch_id = v.batch_id
                     AND d.attraction_id = v.attraction_id
                    WHERE {where}
                    """,
                    parameters,
                ).fetchone()[0]
            points = [
                {
                    "period": row["period"],
                    "record_count": int(row["record_count"] or 0),
                    "tourist_count": int(row["tourist_count"] or 0),
                    "avg_satisfaction": rounded(row["avg_satisfaction"], 2),
                    "avg_total_cost": rounded(row["avg_total_cost"], 2),
                    "avg_stay_duration": rounded(row["avg_stay_duration"], 2),
                }
                for row in rows
            ]
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=total_records,
                    tourist_count=int(total_tourists or 0),
                ),
                "granularity": granularity,
                "points": points,
            }

    def attractions(
        self,
        filters: TourismFilters,
        *,
        sort_by: str = "record_count",
        order: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """返回分页后的景点指标，并补充样本占比和样本充足性。"""
        filters.validate()
        sort_columns = {
            "record_count": "record_count",
            "tourist_count": "tourist_count",
            "avg_satisfaction": "avg_satisfaction",
            "avg_stay_duration": "avg_stay_duration",
            "avg_total_cost": "avg_total_cost",
            "sample_share": "sample_share",
            "low_satisfaction_rate": "low_satisfaction_rate",
        }
        if sort_by not in sort_columns:
            raise ValueError("不支持的排序字段")
        direction = "DESC" if order.lower() == "desc" else "ASC"
        if not 1 <= limit <= 200:
            raise ValueError("limit 必须在 1-200 之间")
        if offset < 0:
            raise ValueError("offset 不能为负数")
        if not self.path.exists():
            return {
                **self._empty("尚未导入游客行为数据。"),
                "items": [],
                "total": 0,
                "limit": limit,
                "offset": offset,
                "sample_sufficient": False,
            }
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return {
                    **self._empty("尚未完成游客行为数据导入。"),
                    "items": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                    "sample_sufficient": False,
                }
            overview = self._overview_row(connection, batch["batch_id"])
            if overview is not None and not self._has_filters(filters):
                total = int(
                    connection.execute(
                        """
                        SELECT COUNT(*) FROM ads_attraction_metrics
                        WHERE batch_id = ?
                        """,
                        (batch["batch_id"],),
                    ).fetchone()[0]
                )
                rows = connection.execute(
                    f"""
                    SELECT d.attraction_id, d.attraction_name,
                           d.canonical_type, d.type_conflict,
                           a.record_count, a.tourist_count, a.sample_share,
                           a.avg_satisfaction, a.low_satisfaction_rate,
                           a.avg_stay_duration, a.avg_total_cost,
                           a.free_ticket_rate, a.secondary_spend_ratio
                    FROM ads_attraction_metrics AS a
                    JOIN dim_attraction AS d
                      ON d.batch_id = a.batch_id
                     AND d.attraction_id = a.attraction_id
                    WHERE a.batch_id = ?
                    ORDER BY a.{sort_columns[sort_by]} {direction},
                             d.attraction_name
                    LIMIT ? OFFSET ?
                    """,
                    (batch["batch_id"], limit, offset),
                )
                items = [
                    {
                        "attraction_id": row["attraction_id"],
                        "attraction_name": row["attraction_name"],
                        "canonical_type": row["canonical_type"],
                        "type_conflict": bool(row["type_conflict"]),
                        "record_count": int(row["record_count"] or 0),
                        "tourist_count": int(row["tourist_count"] or 0),
                        "sample_share": rounded(row["sample_share"], 4),
                        "avg_satisfaction": rounded(
                            row["avg_satisfaction"], 2
                        ),
                        "low_satisfaction_rate": rounded(
                            row["low_satisfaction_rate"], 4
                        ),
                        "avg_stay_duration": rounded(
                            row["avg_stay_duration"], 2
                        ),
                        "avg_total_cost": rounded(row["avg_total_cost"], 2),
                        "free_ticket_rate": rounded(
                            row["free_ticket_rate"], 4
                        ),
                        "secondary_spend_ratio": rounded(
                            row["secondary_spend_ratio"], 4
                        ),
                        "sample_sufficient": int(row["record_count"] or 0) >= 30,
                    }
                    for row in rows
                ]
                total_records = int(overview["record_count"] or 0)
                total_tourists = int(overview["tourist_count"] or 0)
                return {
                    **self._envelope(
                        connection,
                        batch,
                        record_count=total_records,
                        tourist_count=total_tourists,
                        warning=(
                            "当前筛选样本少于 30 条，均值仅供参考。"
                            if 0 < total_records < 30
                            else None
                        ),
                    ),
                    "items": items,
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "sample_sufficient": total_records >= 30,
                    "page_record_count": sum(
                        item["record_count"] for item in items
                    ),
                }
            where, parameters = self._scope(batch["batch_id"], filters)
            total_row = connection.execute(
                f"""
                SELECT COUNT(*) FROM (
                    SELECT v.attraction_id
                    FROM fact_tourism_visit AS v
                    JOIN dim_attraction AS d
                      ON d.batch_id = v.batch_id
                     AND d.attraction_id = v.attraction_id
                    WHERE {where}
                    GROUP BY v.attraction_id
                )
                """,
                parameters,
            ).fetchone()
            total = int(total_row[0] or 0)
            params = [*parameters, limit, offset]
            items = []
            for row in connection.execute(
                f"""
                SELECT d.attraction_id, d.attraction_name, d.canonical_type,
                       d.type_conflict, COUNT(*) AS record_count,
                       COUNT(DISTINCT v.tourist_id) AS tourist_count,
                       AVG(v.satisfaction) AS avg_satisfaction,
                       AVG(CASE WHEN v.satisfaction <= 3 THEN 1.0 ELSE 0.0 END)
                           AS low_satisfaction_rate,
                       AVG(v.stay_duration) AS avg_stay_duration,
                       AVG(v.total_cost) AS avg_total_cost,
                       AVG(CASE WHEN v.ticket_cost = 0 THEN 1.0 ELSE 0.0 END)
                           AS free_ticket_rate,
                       CASE WHEN SUM(v.total_cost) > 0
                            THEN SUM(v.food_cost + v.shopping_cost
                                     + v.entertainment_cost)
                                 / SUM(v.total_cost)
                            ELSE NULL END AS secondary_spend_ratio
                FROM fact_tourism_visit AS v
                JOIN dim_attraction AS d
                  ON d.batch_id = v.batch_id AND d.attraction_id = v.attraction_id
                WHERE {where}
                GROUP BY d.attraction_id, d.attraction_name, d.canonical_type,
                         d.type_conflict
                ORDER BY {sort_columns[sort_by]} {direction}, d.attraction_name
                LIMIT ? OFFSET ?
                """,
                params,
            ):
                item = {
                    "attraction_id": row["attraction_id"],
                    "attraction_name": row["attraction_name"],
                    "canonical_type": row["canonical_type"],
                    "type_conflict": bool(row["type_conflict"]),
                    "record_count": int(row["record_count"] or 0),
                    "tourist_count": int(row["tourist_count"] or 0),
                    "sample_share": None,
                    "avg_satisfaction": rounded(row["avg_satisfaction"], 2),
                    "low_satisfaction_rate": rounded(
                        row["low_satisfaction_rate"], 4
                    ),
                    "avg_stay_duration": rounded(row["avg_stay_duration"], 2),
                    "avg_total_cost": rounded(row["avg_total_cost"], 2),
                    "free_ticket_rate": rounded(row["free_ticket_rate"], 4),
                    "secondary_spend_ratio": rounded(
                        row["secondary_spend_ratio"], 4
                    ),
                    "sample_sufficient": int(row["record_count"] or 0) >= 30,
                }
                items.append(item)
            scope_count = sum(item["record_count"] for item in items)
            total_scope = connection.execute(
                f"""
                SELECT COUNT(*), COUNT(DISTINCT v.tourist_id)
                FROM fact_tourism_visit AS v
                JOIN dim_attraction AS d
                  ON d.batch_id = v.batch_id AND d.attraction_id = v.attraction_id
                WHERE {where}
                """,
                parameters,
            ).fetchone()
            total_records = int(total_scope[0] or 0)
            for item in items:
                item["sample_share"] = (
                    rounded(item["record_count"] / total_records, 4)
                    if total_records
                    else 0.0
                )
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=total_records,
                    tourist_count=int(total_scope[1] or 0),
                    warning=(
                        "当前筛选样本少于 30 条，均值仅供参考。"
                        if 0 < total_records < 30
                        else None
                    ),
                ),
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
                "sample_sufficient": total_records >= 30,
                "page_record_count": scope_count,
            }

    def profiles(self, filters: TourismFilters) -> dict[str, Any]:
        """按年龄、性别和同行人数聚合客群画像。"""
        filters.validate()
        if not self.path.exists():
            return {
                **self._empty("尚未导入游客行为数据。"),
                "blocks": {"age_band": [], "gender": [], "group_size": []},
            }
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return {
                    **self._empty("尚未完成游客行为数据导入。"),
                    "blocks": {"age_band": [], "gender": [], "group_size": []},
                }
            overview = self._overview_row(connection, batch["batch_id"])
            if overview is not None and not self._has_filters(filters):
                blocks: dict[str, list[dict[str, Any]]] = {}
                for dimension in ("age_band", "gender", "group_size"):
                    rows = list(
                        connection.execute(
                            """
                            SELECT segment_key, record_count, tourist_count,
                                   avg_satisfaction, avg_total_cost,
                                   avg_stay_duration
                            FROM ads_segment_metrics
                            WHERE batch_id = ? AND dimension_type = ?
                            """,
                            (batch["batch_id"], dimension),
                        )
                    )
                    if dimension == "age_band":
                        rows.sort(
                            key=lambda row: _age_band_sort_key(
                                row["segment_key"]
                            )
                        )
                    elif dimension == "group_size":
                        rows.sort(key=lambda row: int(row["segment_key"]))
                    else:
                        rows.sort(
                            key=lambda row: int(row["record_count"] or 0),
                            reverse=True,
                        )
                    blocks[dimension] = [
                        {
                            "segment": str(row["segment_key"]),
                            "record_count": int(row["record_count"] or 0),
                            "tourist_count": int(row["tourist_count"] or 0),
                            "avg_satisfaction": rounded(
                                row["avg_satisfaction"], 2
                            ),
                            "avg_total_cost": rounded(
                                row["avg_total_cost"], 2
                            ),
                            "avg_stay_duration": rounded(
                                row["avg_stay_duration"], 2
                            ),
                        }
                        for row in rows
                    ]
                return {
                    **self._envelope(
                        connection,
                        batch,
                        record_count=int(overview["record_count"] or 0),
                        tourist_count=int(overview["tourist_count"] or 0),
                    ),
                    "blocks": blocks,
                }
            where, parameters = self._scope(batch["batch_id"], filters)
            blocks: dict[str, list[dict[str, Any]]] = {}
            for dimension in ("age_band", "gender", "group_size"):
                blocks[dimension] = [
                    {
                        "segment": str(row["segment"]),
                        "record_count": int(row["record_count"] or 0),
                        "tourist_count": int(row["tourist_count"] or 0),
                        "avg_satisfaction": rounded(row["avg_satisfaction"], 2),
                        "avg_total_cost": rounded(row["avg_total_cost"], 2),
                        "avg_stay_duration": rounded(
                            row["avg_stay_duration"], 2
                        ),
                    }
                    for row in connection.execute(
                        f"""
                        SELECT v.{dimension} AS segment,
                               COUNT(*) AS record_count,
                               COUNT(DISTINCT v.tourist_id) AS tourist_count,
                               AVG(v.satisfaction) AS avg_satisfaction,
                               AVG(v.total_cost) AS avg_total_cost,
                               AVG(v.stay_duration) AS avg_stay_duration
                        FROM fact_tourism_visit AS v
                        JOIN dim_attraction AS d
                          ON d.batch_id = v.batch_id
                         AND d.attraction_id = v.attraction_id
                        WHERE {where}
                        GROUP BY v.{dimension}
                        ORDER BY v.{dimension}
                        """,
                        parameters,
                    )
                ]
            scope = connection.execute(
                f"""
                SELECT COUNT(*), COUNT(DISTINCT v.tourist_id)
                FROM fact_tourism_visit AS v
                JOIN dim_attraction AS d
                  ON d.batch_id = v.batch_id AND d.attraction_id = v.attraction_id
                WHERE {where}
                """,
                parameters,
            ).fetchone()
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=int(scope[0] or 0),
                    tourist_count=int(scope[1] or 0),
                ),
                "blocks": blocks,
            }

    def spending(
        self,
        filters: TourismFilters,
        group_by: str = "overall",
    ) -> dict[str, Any]:
        """按整体、景点类型或年龄段聚合五类消费结构。"""
        filters.validate()
        if group_by not in {"overall", "attraction_type", "age_band"}:
            raise ValueError("group_by 只能是 overall、attraction_type 或 age_band")
        if not self.path.exists():
            return {**self._empty("尚未导入游客行为数据。"), "items": []}
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return {
                    **self._empty("尚未完成游客行为数据导入。"),
                    "items": [],
                }
            overview = self._overview_row(connection, batch["batch_id"])
            if (
                overview is not None
                and not self._has_filters(filters)
                and group_by == "overall"
            ):
                rows = {
                    row["component"]: row
                    for row in connection.execute(
                        """
                        SELECT component, amount_sum, amount_share, record_count
                        FROM ads_spending_mix
                        WHERE batch_id = ? AND scope_type = 'overall'
                        """,
                        (batch["batch_id"],),
                    )
                }
                total_sum = float(overview["total_spend"] or 0)
                items = [
                    {
                        "scope_key": "全部",
                        "record_count": int(overview["record_count"] or 0),
                        "total_spend": rounded(total_sum, 2),
                        "components": [
                            {
                                "key": key,
                                "label": label,
                                "amount": rounded(
                                    float(
                                        rows[key]["amount_sum"] or 0
                                    )
                                    if key in rows
                                    else 0.0,
                                    2,
                                ),
                                "share": (
                                    rounded(
                                        rows[key]["amount_share"], 4
                                    )
                                    if key in rows
                                    else None
                                ),
                            }
                            for key, _, label in COMPONENTS
                        ],
                    }
                ]
                return {
                    **self._envelope(
                        connection,
                        batch,
                        record_count=int(overview["record_count"] or 0),
                        tourist_count=int(overview["tourist_count"] or 0),
                    ),
                    "group_by": group_by,
                    "items": items,
                }
            where, parameters = self._scope(batch["batch_id"], filters)
            if group_by == "overall":
                group_expression = "'全部'"
                group_alias = "scope_key"
            elif group_by == "attraction_type":
                group_expression = "d.canonical_type"
                group_alias = "scope_key"
            else:
                group_expression = "v.age_band"
                group_alias = "scope_key"
            rows = list(
                connection.execute(
                    f"""
                    SELECT {group_expression} AS {group_alias},
                           COUNT(*) AS record_count,
                           SUM(v.ticket_cost) AS ticket_sum,
                           SUM(v.food_cost) AS food_sum,
                           SUM(v.shopping_cost) AS shopping_sum,
                           SUM(v.transport_cost) AS transport_sum,
                           SUM(v.entertainment_cost) AS entertainment_sum,
                           SUM(v.total_cost) AS total_sum
                    FROM fact_tourism_visit AS v
                    JOIN dim_attraction AS d
                      ON d.batch_id = v.batch_id
                     AND d.attraction_id = v.attraction_id
                    WHERE {where}
                    GROUP BY {group_expression}
                    ORDER BY total_sum DESC
                    """,
                    parameters,
                )
            )
            items = []
            for row in rows:
                total_sum = float(row["total_sum"] or 0)
                values = {
                    key: float(row[f"{key}_sum"] or 0)
                    for key, _, _ in COMPONENTS
                }
                items.append(
                    {
                        "scope_key": str(row["scope_key"]),
                        "record_count": int(row["record_count"] or 0),
                        "total_spend": rounded(total_sum, 2),
                        "components": [
                            {
                                "key": key,
                                "label": label,
                                "amount": rounded(values[key], 2),
                                "share": (
                                    rounded(values[key] / total_sum, 4)
                                    if total_sum
                                    else None
                                ),
                            }
                            for key, _, label in COMPONENTS
                        ],
                    }
                )
            scope = connection.execute(
                f"""
                SELECT COUNT(*), COUNT(DISTINCT v.tourist_id)
                FROM fact_tourism_visit AS v
                JOIN dim_attraction AS d
                  ON d.batch_id = v.batch_id AND d.attraction_id = v.attraction_id
                WHERE {where}
                """,
                parameters,
            ).fetchone()
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=int(scope[0] or 0),
                    tourist_count=int(scope[1] or 0),
                ),
                "group_by": group_by,
                "items": items,
            }

    def quality(self) -> dict[str, Any]:
        """返回数据质量检查、批次计数和景点类型冲突。"""
        if not self.path.exists():
            return self._empty_quality("尚未导入游客行为数据。")
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return self._empty_quality("尚未完成游客行为数据导入。")
            overview = self._overview_row(connection, batch["batch_id"])
            checks = [
                {
                    "check_id": row["check_id"],
                    "category": row["category"],
                    "severity": row["severity"],
                    "title": row["title"],
                    "expected": row["expected"],
                    "actual": row["actual"],
                    "passed": bool(row["passed"]),
                    "detail": json_value(row["detail_json"], {}),
                }
                for row in connection.execute(
                    """
                    SELECT check_id, category, severity, title, expected, actual,
                           passed, detail_json
                    FROM dq_tourism_quality
                    WHERE batch_id = ?
                    ORDER BY id
                    """,
                    (batch["batch_id"],),
                )
            ]
            counts = connection.execute(
                """
                SELECT COUNT(*) AS variant_rows,
                       COUNT(DISTINCT content_hash) AS unique_contents
                FROM dim_attraction_content_variant WHERE batch_id = ?
                """,
                (batch["batch_id"],),
            ).fetchone()
            type_conflicts = [
                {
                    "attraction_id": row["attraction_id"],
                    "attraction_name": row["attraction_name"],
                    "canonical_type": row["canonical_type"],
                    "candidates": json_value(row["type_candidates_json"], []),
                }
                for row in connection.execute(
                    """
                    SELECT attraction_id, attraction_name, canonical_type,
                           type_candidates_json
                    FROM dim_attraction
                    WHERE batch_id = ? AND type_conflict = 1
                    ORDER BY attraction_name
                    """,
                    (batch["batch_id"],),
                )
            ]
            if overview is not None:
                record_count = int(overview["record_count"] or 0)
                tourist_count = int(overview["tourist_count"] or 0)
            else:
                scope = connection.execute(
                    """
                    SELECT COUNT(*), COUNT(DISTINCT tourist_id)
                    FROM fact_tourism_visit WHERE batch_id = ?
                    """,
                    (batch["batch_id"],),
                ).fetchone()
                record_count = int(scope[0] or 0)
                tourist_count = int(scope[1] or 0)
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=record_count,
                    tourist_count=tourist_count,
                ),
                "status": batch["status"],
                "elapsed": {
                    "started_at": batch["started_at"],
                    "finished_at": batch["finished_at"],
                },
                "counts": {
                    "raw_row_count": int(batch["raw_row_count"] or 0),
                    "fact_row_count": int(batch["fact_row_count"] or 0),
                    "tourist_count": tourist_count,
                    "attraction_count": connection.execute(
                        "SELECT COUNT(*) FROM dim_attraction WHERE batch_id = ?",
                        (batch["batch_id"],),
                    ).fetchone()[0],
                    "variants": int(counts["variant_rows"] or 0),
                    "unique_contents": int(counts["unique_contents"] or 0),
                    "duplicate_key_rows": int(batch["duplicate_key_rows"] or 0),
                    "duplicate_key_groups": connection.execute(
                        """
                        SELECT COUNT(*) FROM (
                            SELECT tourist_id, visit_date, attraction_id
                            FROM fact_tourism_visit
                            WHERE batch_id = ? AND duplicate_key_flag = 1
                            GROUP BY tourist_id, visit_date, attraction_id
                        )
                        """,
                        (batch["batch_id"],),
                    ).fetchone()[0],
                    "type_conflicts": len(type_conflicts),
                    "warning_count": int(batch["warning_count"] or 0),
                },
                "checks": checks,
                "type_conflicts": type_conflicts,
            }

    def route_candidates(
        self,
        *,
        interests: list[str] | None = None,
        companions: str = "general",
        available_minutes: int = 180,
        limit: int = 8,
        min_sample: int = 30,
    ) -> dict[str, Any]:
        """从高样本景点中筛选符合兴趣、时长和同行类型的候选。"""
        if not 1 <= limit <= 50:
            raise ValueError("limit 必须在 1-50 之间")
        if min_sample < 1:
            raise ValueError("min_sample 必须大于 0")
        if not self.path.exists():
            return {**self._empty("尚未导入游客行为数据。"), "items": []}
        with self._connect() as connection:
            batch = self._active_batch(connection)
            if batch is None:
                return {
                    **self._empty("尚未完成游客行为数据导入。"),
                    "items": [],
                }
            overview = self._overview_row(connection, batch["batch_id"])
            if overview is not None:
                scope_record_count = int(overview["record_count"] or 0)
                scope_tourist_count = int(overview["tourist_count"] or 0)
            else:
                scope = connection.execute(
                    """
                    SELECT COUNT(*), COUNT(DISTINCT tourist_id)
                    FROM fact_tourism_visit WHERE batch_id = ?
                    """,
                    (batch["batch_id"],),
                ).fetchone()
                scope_record_count = int(scope[0] or 0)
                scope_tourist_count = int(scope[1] or 0)
            rows = list(
                connection.execute(
                    """
                    SELECT d.attraction_id, d.attraction_name, d.canonical_type,
                           a.record_count, a.avg_satisfaction,
                           a.avg_stay_duration, a.sample_share
                    FROM ads_attraction_metrics AS a
                    JOIN dim_attraction AS d
                      ON d.batch_id = a.batch_id
                     AND d.attraction_id = a.attraction_id
                    WHERE a.batch_id = ? AND a.record_count >= ?
                    ORDER BY a.record_count DESC
                    """,
                    (batch["batch_id"], min_sample),
                )
            )
            if not rows:
                return {
                    **self._envelope(
                        connection,
                        batch,
                        record_count=scope_record_count,
                        tourist_count=scope_tourist_count,
                    ),
                    "items": [],
                    "warning": "没有满足最小样本量的景点。",
                }
            requested_interests = interests or []
            eligible_rows = [
                row
                for row in rows
                if float(row["avg_stay_duration"] or 0) * 60
                <= available_minutes
            ]
            if not eligible_rows:
                return {
                    **self._envelope(
                        connection,
                        batch,
                        record_count=scope_record_count,
                        tourist_count=scope_tourist_count,
                    ),
                    "items": [],
                    "available_minutes": available_minutes,
                    "warning": (
                        "没有平均停留时长在可用游览时间内的景点；"
                        "当前时长只作候选筛选，不代表完整路线排程。"
                    ),
                }
            max_records = max(
                int(row["record_count"] or 0) for row in eligible_rows
            )
            candidates = []
            for row in eligible_rows:
                type_name = row["canonical_type"]
                match_count = sum(
                    type_name in INTEREST_TYPES.get(interest, set())
                    for interest in requested_interests
                )
                interest_match = (
                    match_count / len(requested_interests)
                    if requested_interests
                    else 0.5
                )
                satisfaction = float(row["avg_satisfaction"] or 2.0)
                satisfaction_score = max(0.0, min(1.0, (satisfaction - 2.0) / 3.0))
                heat_score = (
                    float(row["record_count"] or 0) / max_records
                    if max_records
                    else 0.0
                )
                stay_minutes = float(row["avg_stay_duration"] or 0) * 60
                stay_fit = (
                    1 - min(
                        abs(stay_minutes - min(90, available_minutes))
                        / max(available_minutes, 1),
                        1.0,
                    )
                    if stay_minutes
                    else 0.5
                )
                companion_affinity = 0.5
                score = 100 * (
                    0.30 * interest_match
                    + 0.25 * satisfaction_score
                    + 0.20 * heat_score
                    + 0.15 * stay_fit
                    + 0.10 * companion_affinity
                )
                candidates.append(
                    {
                        "attraction_id": row["attraction_id"],
                        "attraction_name": row["attraction_name"],
                        "attraction_type": type_name,
                        "sample_size": int(row["record_count"] or 0),
                        "avg_satisfaction": rounded(row["avg_satisfaction"], 2),
                        "avg_stay_minutes": rounded(stay_minutes, 0),
                        "sample_share": rounded(row["sample_share"], 4),
                        "score": round(score, 2),
                        "data_basis": "historical_sample",
                        "explanation": (
                            f"2025 年历史样例中样本量 {int(row['record_count'])} 条，"
                            f"平均满意度 {rounded(row['avg_satisfaction'], 2)}；"
                            f"平均停留约 {rounded(stay_minutes, 0)} 分钟，"
                            f"可用时间 {available_minutes} 分钟；"
                            "该分数只用于候选排序，不代表实时客流或导航距离。"
                        ),
                    }
                )
            candidates.sort(key=lambda item: item["score"], reverse=True)
            return {
                **self._envelope(
                    connection,
                    batch,
                    record_count=scope_record_count,
                    tourist_count=scope_tourist_count,
                ),
                "items": candidates[:limit],
                "requested_interests": requested_interests,
                "companions": companions,
                "available_minutes": available_minutes,
                "warning": (
                    "当前没有真实同行关系字段；companion_affinity 使用 0.5 的"
                    "占位值，不能解释为真实亲子或老人适配度。"
                    "available_minutes 只过滤单个候选的平均停留时长，"
                    "不是完整路线排程。"
                ),
            }


tourism_store = TourismStore(settings.tourism_db_path)

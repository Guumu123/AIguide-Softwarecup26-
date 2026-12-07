from __future__ import annotations

import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from app.services.tourism import TourismFilters, tourism_store


router = APIRouter(prefix="/admin/tourism", tags=["tourism"])


def tourism_filters(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    attraction_id: str | None = Query(default=None, max_length=64),
    attraction_type: str | None = Query(default=None, max_length=80),
    age_band: str | None = Query(default=None, max_length=24),
    gender: str | None = Query(default=None, max_length=24),
    group_size: int | None = Query(default=None, ge=1, le=20),
) -> TourismFilters:
    return TourismFilters(
        date_from=date_from,
        date_to=date_to,
        attraction_id=attraction_id,
        attraction_type=attraction_type,
        age_band=age_band,
        gender=gender,
        group_size=group_size,
    )


def run_query(query: Callable[[], dict]) -> dict:
    try:
        return query()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail=f"游客分析数据库不可读: {exc}",
        ) from exc


@router.get("/meta")
async def tourism_meta() -> dict:
    return run_query(tourism_store.meta)


@router.get("/overview")
async def tourism_overview(
    filters: TourismFilters = Depends(tourism_filters),
) -> dict:
    return run_query(lambda: tourism_store.overview(filters))


@router.get("/trends")
async def tourism_trends(
    granularity: str = Query(default="month", pattern="^(day|month)$"),
    filters: TourismFilters = Depends(tourism_filters),
) -> dict:
    return run_query(lambda: tourism_store.trends(filters, granularity))


@router.get("/attractions")
async def tourism_attractions(
    sort_by: str = Query(
        default="record_count",
        pattern=(
            "^(record_count|tourist_count|avg_satisfaction|"
            "avg_stay_duration|avg_total_cost|sample_share|"
            "low_satisfaction_rate)$"
        ),
    ),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    filters: TourismFilters = Depends(tourism_filters),
) -> dict:
    return run_query(
        lambda: tourism_store.attractions(
            filters,
            sort_by=sort_by,
            order=order,
            limit=limit,
            offset=offset,
        )
    )


@router.get("/profiles")
async def tourism_profiles(
    filters: TourismFilters = Depends(tourism_filters),
) -> dict:
    return run_query(lambda: tourism_store.profiles(filters))


@router.get("/spending")
async def tourism_spending(
    group_by: str = Query(
        default="overall",
        pattern="^(overall|attraction_type|age_band)$",
    ),
    filters: TourismFilters = Depends(tourism_filters),
) -> dict:
    return run_query(lambda: tourism_store.spending(filters, group_by))


@router.get("/quality")
async def tourism_quality() -> dict:
    return run_query(tourism_store.quality)


@router.get("/route-candidates")
async def tourism_route_candidates(
    interest: list[str] = Query(default=[]),
    companions: str = Query(default="general", pattern="^(general|elderly|children)$"),
    available_minutes: int = Query(default=180, ge=30, le=720),
    limit: int = Query(default=8, ge=1, le=50),
    min_sample: int = Query(default=30, ge=1, le=10000),
) -> dict:
    return run_query(
        lambda: tourism_store.route_candidates(
            interests=interest,
            companions=companions,
            available_minutes=available_minutes,
            limit=limit,
            min_sample=min_sample,
        )
    )

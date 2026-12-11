"""游客端辅助接口：形象配置和路线推荐。

路线当前基于静态景点表、兴趣、可用时长和同行类型生成，不使用 GPS，
生成结果会写入 route_recommendation 供后台做效果分析。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.models.public import RouteRequest
from app.services.store import store


router = APIRouter()


SPOTS = [
    {
        "id": "ls-buddha",
        "name": "灵山大佛",
        "minutes": 75,
        "interests": ["历史文化", "建筑艺术"],
        "highlight": "了解大佛建造背景与88米通高的构成，乘电梯可减少台阶。",
        "rest": "大佛平台设有休息区。",
    },
    {
        "id": "ls-nine-dragons",
        "name": "九龙灌浴",
        "minutes": 35,
        "interests": ["历史文化", "亲子游览"],
        "highlight": "结合佛祖诞生故事观看动态表演，提前十分钟到场占位。",
        "rest": "广场周边有座椅和饮水点。",
    },
    {
        "id": "ls-palace",
        "name": "灵山梵宫",
        "minutes": 70,
        "interests": ["建筑艺术", "历史文化"],
        "highlight": "重点讲解穹顶、木雕、壁画与琉璃艺术，是室内休息的好选择。",
        "rest": "馆内可长时间停留，适合老人休息。",
    },
    {
        "id": "ls-five-mandala",
        "name": "五印坛城",
        "minutes": 45,
        "interests": ["建筑艺术", "历史文化"],
        "highlight": "了解藏传佛教建筑与五印含义，适合对文化细节感兴趣的游客。",
        "rest": "出口附近有休憩空间。",
    },
    {
        "id": "ls-brahma-palace",
        "name": "曼飞龙塔",
        "minutes": 30,
        "interests": ["建筑艺术", "自然风光"],
        "highlight": "南传佛教风格建筑，适合拍照和轻松漫步。",
        "rest": "周边步道较平缓。",
    },
    {
        "id": "ls-nianhua-bay",
        "name": "拈花湾",
        "minutes": 90,
        "interests": ["自然风光", "亲子游览"],
        "highlight": "安排慢行、园林与夜间灯光体验；与灵山大佛核心区需另行预留交通。",
        "rest": "街区内餐饮和休息点较多。",
    },
]


@router.get("/avatar/config")
async def avatar_config() -> dict:
    """读取管理端保存的数字人形象配置。"""
    return store.get_avatar()


@router.post("/routes/recommend")
async def recommend_route(request: RouteRequest) -> dict:
    """按兴趣、时长和同行类型生成一条可演示的静态路线。"""
    interests = set(request.interests)
    preferred = [
        spot
        for spot in SPOTS
        if not interests or interests.intersection(spot["interests"])
    ]
    preferred.sort(
        key=lambda spot: (
            -len(interests.intersection(spot["interests"])),
            spot["id"] != "ls-buddha",
            spot["minutes"],
        )
    )

    selected = []
    remaining = request.available_minutes
    for spot in preferred:
        if spot["minutes"] <= remaining:
            selected.append(spot)
            remaining -= spot["minutes"]
    if not selected:
        selected = [SPOTS[0]]

    if request.companions == "elderly":
        pace = "轻松节奏：优先电梯、室内景点和连续休息点，单段步行不超过 20 分钟。"
    elif request.companions == "children":
        pace = "亲子节奏：把动态表演和互动景点放在前段，预留零食与洗手间时间。"
    else:
        pace = "均衡节奏：按兴趣排序，景点之间预留 10 分钟步行与拍照时间。"

    total = sum(spot["minutes"] for spot in selected)
    route = [
        {
            "order": index + 1,
            "id": spot["id"],
            "name": spot["name"],
            "minutes": spot["minutes"],
            "highlight": spot["highlight"],
            "rest": spot["rest"]
            if request.companions in {"elderly", "children"}
            else None,
        }
        for index, spot in enumerate(selected)
    ]
    # 先落库再返回，确保后续可以统计采纳率、完成率和评分。
    route_id = store.record_route(
        session_id=request.session_id,
        interests=request.interests,
        companions=request.companions,
        available_minutes=request.available_minutes,
        total_minutes=total,
        route=route,
    )
    return {
        "route_id": route_id,
        "summary": {
            "total_minutes": total,
            "remaining_minutes": max(0, request.available_minutes - total),
            "pace": pace,
        },
        "route": route,
    }


@router.post("/routes/{route_id}/adopt")
async def adopt_route(route_id: int) -> dict:
    """标记游客已采纳某条推荐路线。"""
    if not store.adopt_route(route_id):
        raise HTTPException(status_code=404, detail="路线不存在")
    return {"route_id": route_id, "adopted": True}

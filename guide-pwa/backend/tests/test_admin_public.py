from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_admin_overview_has_source_and_kpis() -> None:
    response = client.get("/api/admin/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "sample"
    assert len(body["kpis"]) == 4
    assert body["recent_conversations"]


def test_route_recommendation_respects_duration_and_companion() -> None:
    response = client.post(
        "/api/routes/recommend",
        json={
            "interests": ["历史文化", "建筑艺术"],
            "available_minutes": 180,
            "companions": "elderly",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["route"]
    assert body["summary"]["total_minutes"] <= 180
    assert all("rest" in spot for spot in body["route"])
    assert "轻松节奏" in body["summary"]["pace"]
    adopted = client.post(f"/api/routes/{body['route_id']}/adopt")
    assert adopted.status_code == 200
    analytics = client.get("/api/admin/routes/analytics").json()
    assert analytics["source"] == "local-db"
    assert analytics["summary"]["generated"] == 1
    assert analytics["summary"]["adopted"] == 1


def test_avatar_update_and_public_config() -> None:
    update = {
        "name": "测试向导",
        "skin_id": "shizuku",
        "model_url": "/live2d/shizuku/shizuku.model3.json",
        "voice_id": "Tina",
        "voice_speed": 1.1,
        "speech_style": "concise",
        "ui_theme": "zen_cyan",
        "published": True,
    }
    response = client.put("/api/admin/avatar", json=update)
    assert response.status_code == 200
    public = client.get("/api/avatar/config")
    assert public.status_code == 200
    assert public.json()["name"] == "测试向导"
    assert public.json()["voice_speed"] == 1.1


def test_local_knowledge_upload_and_retrieve() -> None:
    response = client.post(
        "/api/admin/knowledge/upload",
        files={
            "file": (
                "灵山资料.txt",
                "灵山大佛通高88米，佛体79米，莲花瓣9米。".encode(),
                "text/plain",
            )
        },
        data={"doc_type": "FAQ"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "local-db"
    assert body["document"]["chunk_count"] == 1

    knowledge = client.get("/api/admin/knowledge").json()
    assert any(
        item["filename"] == "灵山资料.txt" for item in knowledge["documents"]
    )

    retrieve = client.post(
        "/api/admin/knowledge/retrieve",
        json={"query": "灵山大佛通高多少米", "top_k": 4},
    )
    assert retrieve.status_code == 200
    assert retrieve.json()["source"] == "local"
    assert "88米" in retrieve.json()["items"][0]["content"]


def test_local_faq_crud_participates_in_retrieval() -> None:
    created = client.post(
        "/api/admin/knowledge/faqs",
        json={
            "question": "九龙灌浴平日几点表演？",
            "answer": "平日 10:00、11:30、13:30、15:00，具体以景区公告为准。",
            "category": "表演信息",
            "priority": 20,
            "enabled": True,
        },
    )
    assert created.status_code == 200
    faq_id = created.json()["faq"]["id"]

    result = client.post(
        "/api/admin/knowledge/retrieve",
        json={"query": "九龙灌浴表演时间", "top_k": 2},
    )
    assert result.status_code == 200
    assert result.json()["source"] == "local"
    assert "10:00" in result.json()["items"][0]["content"]

    deleted = client.delete(f"/api/admin/knowledge/faqs/{faq_id}")
    assert deleted.status_code == 200


def test_avatar_is_persisted_in_local_store() -> None:
    update = {
        "name": "持久化向导",
        "skin_id": "deepfish",
        "model_url": "/live2d-models/deepfish/deepfish.model3.json",
        "preview_url": None,
        "voice_id": "Ethan",
        "voice_speed": 1.0,
        "speech_style": "family",
        "ui_theme": "zen_cyan",
        "license_note": "测试授权说明",
        "published": True,
    }
    response = client.put("/api/admin/avatar", json=update)
    assert response.status_code == 200
    assert response.json()["source"] == "local-db"
    avatar = client.get("/api/admin/avatar").json()
    assert avatar["profile"]["name"] == "持久化向导"
    assert avatar["profile"]["license_note"] == "测试授权说明"


def test_sentiment_marks_estimated_value() -> None:
    response = client.get("/api/admin/sentiment")
    assert response.status_code == 200
    body = response.json()
    assert body["estimated"] is True
    assert body["sample_size"] > 0

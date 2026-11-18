from __future__ import annotations

import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.services.store import store  # noqa: E402


FAQS = [
    (
        "灵山大佛有多高？",
        "灵山大佛通高88米，其中佛体79米、莲花瓣9米，总高101.5米；总用铜量725吨。",
        "景点事实",
        100,
    ),
    (
        "九龙灌浴每天有哪些场次？",
        "资料列出的平日场次为10:00、11:30、13:30、15:00；周末及节假日可能加场，请以景区当日广播和公告为准。",
        "表演信息",
        95,
    ),
    (
        "景区门票和开放时间是什么？",
        "资料列出的成人票为210元、半价票105元、门票加观光车联票225元；开放时间和优惠范围请以景区当日公告为准。",
        "票价与开放时间",
        90,
    ),
    (
        "带老人半天怎么游览？",
        "建议南门入园后先看九龙灌浴，再乘观光车前往灵山大佛，随后游览灵山梵宫，最后视体力选择五印坛城；全程预留约4到5小时。",
        "路线建议",
        85,
    ),
]


def main() -> None:
    for question, answer, category, priority in FAQS:
        store.save_faq(
            faq_id=None,
            scenic_area="灵山胜境",
            question=question,
            answer=answer,
            category=category,
            priority=priority,
            enabled=True,
        )
    store.save_avatar(
        {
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
    )
    print(f"seeded {len(FAQS)} FAQs and the deepfish avatar profile")


if __name__ == "__main__":
    main()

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
    (
        "哪些人可以免票游览灵山胜境？",
        "6周岁以下或1.4米以下儿童、70周岁以上老人、现役军人和残疾人可免票游览灵山胜境；6-18周岁未成年人、全日制本科及以下学生、60-69周岁老人可购买105元半价票。优惠范围以景区当日公告为准。",
        "票价与优惠政策",
        100,
    ),
    (
        "拈花湾禅意小镇正常开放时间是什么？",
        "拈花湾禅意小镇正常开放时间为9:00-21:30，冬季闭园时间提前至20:30；香月花街商铺一般为9:30-21:00，具体以景区当日公告为准。",
        "开放时间",
        100,
    ),
    (
        "灵山大佛通高和含台基总高分别是多少？",
        "灵山大佛通高88米，其中佛体79米、莲花瓣9米；含台基总高101.5米。回答总高度时应说明是否包含台基。",
        "景点事实",
        100,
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

"""景区导览数字人的回答规范与场景化提示词。

把"数字人怎么回答"收敛成三层结构：

1. 通用回答规范：身份、事实边界、语音播报形式、长度与收尾；
2. 场景规范：按游客问题类型追加对应的输出结构，当前实现路径规划场景；
3. 资料注入：把本轮检索到的景区资料放进系统提示，并声明资料优先级。

规范全文与设计说明见 技术文档/18_数字人回答规范与路径规划提示词.md。
本模块不依赖 FastAPI、数据库和上游服务，便于单独做提示词回归。
"""

from __future__ import annotations

import re


SCENARIO_GENERAL = "general"
SCENARIO_ROUTE = "route"

# 路径规划意图关键词：命中任一即按路径规划场景作答。
# 刻意不收录"时间""小时""多久"这类过宽的词，避免把事实问题误判成路线问题。
ROUTE_INTENT = re.compile(
    r"路线|行程|怎么走|怎走|走哪|怎么逛|怎么去|怎么到|怎么坐车|怎么坐观光车|"
    r"游览顺序|游玩顺序|先后顺序|先去哪|先看哪|先玩哪|怎么安排|攻略|路线图|路线推荐"
)

# 资料中的路线链条，例如"南门入园→佛足坛→九龙灌浴→……"。
_ROUTE_CHAIN = re.compile(r"(?:路线规划|游览路线|路线)\s*[:：]\s*([^\n]+)")
_ARROW = re.compile(r"→|->|—>|=>")
# 站点名后的括注，例如"灵山大照壁（华夏第一壁）"，播报时只留站点名。
_PARENTHETICAL = re.compile(r"[（(][^）)]*[）)]\s*$")
_CN_NUMBERS = "零一二三四五六七八九十"


BASE_RULES = """【回答规范】
1. 只依据"本轮景区资料"回答，不编造；票价、开放时间、高度、场次、时长等数字尤其不能猜。
2. 资料里有的数字要直接用上：逐字保留数字、单位和"约""半""逾"，不四舍五入、不换算；时间与数量用阿拉伯数字。
3. 资料确实没有时才说"这个我需要帮您确认一下"并指引游客服务中心或问询处，不含糊带过。
4. 口语短句，一句一个意思；不要表格、Markdown、星号、长括注和"如下""如上"。
5. 事实类 1 到 2 句，解释类不超过 4 句；路线类按分步播报；不复述资料原文。
6. 结尾一句话收尾；事实类不要转去推销路线、门票。
"""


ROUTE_RULES = """【路径规划场景规范】（问"怎么走""怎么逛""游览顺序"时执行）
1. 首句给结论：推荐哪条路线、适合谁、大概多久、从哪个门进。
2. 只给一条主路线，不混讲多条路线，不一次列完所有景点。
3. 按站序分步，每站必须单独成句，优先"第一站""第二站"；每站写景点名、建议停留、一句看点或提醒，无依据不写分钟数。
4. 说清站间是步行还是乘观光车、大概几分钟；拈花湾与灵山核心区不在同一片区，要另留交通时间。
5. 给实用提醒：表演提前多久到场、大佛多少级台阶和有无电梯、哪几处有休息点。
6. 游客给了时长、人数或同行类型就据此调整；没有就按半天到一天常规节奏，最后反问一句。
7. 不要箭头长串（→）、不要长括注、不要表格。
"""


def detect_scenario(question: str | None) -> str:
    """按游客问法判断回答场景，当前只区分路径规划与通用问答。

    判断只依赖问句本身，不依赖检索结果，避免把"资料里恰好有路线"的
    事实问题误判成路线推荐。
    """
    if not question:
        return SCENARIO_GENERAL
    if ROUTE_INTENT.search(question):
        return SCENARIO_ROUTE
    return SCENARIO_GENERAL


def build_system_prompt(
    question: str | None,
    context_text: str,
    scenic_area: str = "灵山胜境",
) -> str:
    """构造本轮问答的系统提示词。

    组合顺序固定：身份 → 通用规范 →（命中路径规划时的）场景规范 →
    资料注入。资料永远放在最后，避免被规范文本挤到上下文尾部。
    """
    parts = [f"你是【{scenic_area}】的 AI 向导，为景区游客讲解，亲切干脆，不要官话腔。", BASE_RULES]
    if detect_scenario(question) == SCENARIO_ROUTE:
        parts.append(ROUTE_RULES)
    if context_text:
        parts.append(
            "以下是本轮检索到的景区资料，请优先采用并在关键事实上与资料保持一致：\n"
            + context_text
        )
    else:
        parts.append(
            "当前没有检索到景区资料，只能回答常识性问题或引导游客咨询游客服务中心。"
        )
    return "\n\n".join(parts)


def _cn_number(value: int) -> str:
    """把站序转成中文序号，便于语音播报读成"第一站"。"""
    if value <= 10:
        return _CN_NUMBERS[value]
    if value < 20:
        return "十" + _CN_NUMBERS[value - 10]
    return str(value)


def extract_route_steps(context_text: str) -> list[str]:
    """从检索资料里抽出"路线规划"链条中的站点顺序。

    只做取词，不做规划：资料没有的路线不会被这里凭空生成。
    """
    steps: list[str] = []
    for match in _ROUTE_CHAIN.finditer(context_text or ""):
        chain = match.group(1).strip()
        for part in _ARROW.split(chain):
            name = _PARENTHETICAL.sub("", part).strip()
            if name:
                steps.append(name)
        if steps:
            break
    return steps


def route_fallback_answer(context_text: str, question: str = "") -> str:
    """没有上游模型可用时，用检索到的路线链条生成结构化口播答案。

    只在资料里确实存在"路线规划"链条时返回结果，否则返回空字符串，
    由调用方回退到通用证据句。
    """
    steps = extract_route_steps(context_text)
    if not steps:
        return ""
    lines = [f"根据景区资料，推荐这样走，一共 {len(steps)} 站："]
    for index, name in enumerate(steps, start=1):
        lines.append(f"第{_cn_number(index)}站，{name}。")
    lines.append("每一站的停留时间和走法，您按现场指示牌和人流安排就好。")
    if question:
        lines.append("需要我按您的体力或时间再调整一下这条路线吗？")
    return "\n".join(lines)
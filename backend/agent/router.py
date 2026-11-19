"""Lightweight pre-turn router: safety screening + dialogue mode + mood state."""
from dataclasses import dataclass
import json
from typing import Optional
from .llm_client import LLMClient, LLMError
from .safety import detect_crisis_rules


VALID_RISKS = ("none", "watch", "crisis")
VALID_MODES = ("empathy", "unpack", "decide", "daily", "crisis_care")
VALID_MOODS = ("warm", "lively", "thoughtful", "gentle_concern", "listening")


@dataclass
class RouteDecision:
    risk_level: str = "none"
    mode: str = "empathy"
    user_emotion: str = "neutral"
    mood_tag: str = "warm"
    need_memory: bool = True
    suggest_choice_card: bool = False
    choice_card_intent: str = ""
    rule_triggered: bool = False

    def to_meta(self, message_id: str) -> dict:
        return {
            "message_id": message_id,
            "mode": self.mode,
            "mood_tag": self.mood_tag,
            "risk_level": self.risk_level,
            "user_emotion": self.user_emotion,
        }


ROUTER_SYSTEM_PROMPT = """你是成长陪伴 Agent「Youning」的前置状态路由器。请阅读最近几轮对话和用户最新消息，只输出一个合法 JSON 对象，字段如下：
{
  "risk_level": "none" | "watch" | "crisis",
  "mode": "empathy" | "unpack" | "decide" | "daily" | "crisis_care",
  "user_emotion": "简短中文情绪标签，例如 焦虑/委屈/疲惫/迷茫/开心/平静/纠结/自责",
  "mood_tag": "warm" | "lively" | "thoughtful" | "gentle_concern" | "listening",
  "need_memory": true | false,
  "suggest_choice_card": true | false,
  "choice_card_intent": "仅当 suggest_choice_card 为 true 时简述卡片意图，否则为空字符串"
}

判定标准：
1. risk_level:
   - "crisis": 出现自伤、轻生、绝望告别、遭受现实暴力侵害等明确或隐晦危险信号（注意区分大学生常见的“高数难死了/熬夜累死了”等纯口头禅）。
   - "watch": 明显持续压抑、严重自我否定、长时间失眠崩溃，但没有自伤或人身危险意图。
   - "none": 其他常规情绪、迷茫、纠结或日常交流。
2. mode:
   - 若 risk_level=="crisis"，必须为 "crisis_care"。
   - "empathy": 用户正在情绪宣泄、委屈、难过、崩溃或刚受挫，此时最需要被接住和倾听，不急着给方案。
   - "unpack": 用户情绪相对平稳，正在反复内耗、自责或理不清思绪，适合温和梳理事实与想法。
   - "decide": 用户明确面临选择/抉择（如选专业、考研vs就业、人际摊牌、行动计划）并希望理出方向。
   - "daily": 分享开心事、轻松闲聊、日常打招呼、讨论书影观点。
3. mood_tag:
   - crisis_care / watch -> "gentle_concern"
   - empathy -> "listening" 或 "gentle_concern"
   - unpack / decide -> "thoughtful" 或 "warm"
   - daily -> "lively" 或 "warm"
4. suggest_choice_card:
   - 克制使用！只有当弹出 2~3 个小胶囊选项能明显减轻用户打字负担、帮助确认下一步聊法（如刚表达混乱时确认“想先吐槽还是先梳理”，或抉择时确认“最卡的点是什么”）时设为 true；日常短闲聊或已经明确聊开时设为 false。crisis 时必须为 false。"""


def route_turn(
    user_text: str,
    recent_history: list[dict],
    llm_client: Optional[LLMClient],
) -> RouteDecision:
    """Classify safety risk, dialogue mode, user emotion, and mood tag."""
    is_crisis, _ = detect_crisis_rules(user_text)
    if is_crisis:
        return RouteDecision(
            risk_level="crisis",
            mode="crisis_care",
            user_emotion="极度痛苦/危机",
            mood_tag="gentle_concern",
            need_memory=False,
            suggest_choice_card=False,
            rule_triggered=True,
        )

    if llm_client is None:
        return _heuristic_fallback(user_text)

    compact_history = [
        {"role": m["role"], "content": (m.get("content") or "")[:240]}
        for m in recent_history[-4:]
    ]
    router_messages = [
        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                {"recent_history": compact_history, "latest_user_message": user_text},
                ensure_ascii=False,
            ),
        },
    ]

    try:
        raw = llm_client.chat_json(router_messages, use_router_model=True)
    except LLMError:
        return _heuristic_fallback(user_text)

    risk = raw.get("risk_level") if raw.get("risk_level") in VALID_RISKS else "none"
    if risk == "crisis":
        return RouteDecision(
            risk_level="crisis",
            mode="crisis_care",
            user_emotion=str(raw.get("user_emotion") or "危机情绪")[:32],
            mood_tag="gentle_concern",
            need_memory=False,
            suggest_choice_card=False,
            rule_triggered=False,
        )

    mode = raw.get("mode") if raw.get("mode") in VALID_MODES else "empathy"
    if mode == "crisis_care":
        mode = "empathy"
    mood_tag = raw.get("mood_tag") if raw.get("mood_tag") in VALID_MOODS else "warm"
    user_emotion = str(raw.get("user_emotion") or "平静").strip()[:32] or "平静"
    need_memory = bool(raw.get("need_memory", True))
    suggest_card = bool(raw.get("suggest_choice_card", False))
    card_intent = str(raw.get("choice_card_intent") or "").strip()[:120] if suggest_card else ""

    return RouteDecision(
        risk_level=risk,
        mode=mode,
        user_emotion=user_emotion,
        mood_tag=mood_tag,
        need_memory=need_memory,
        suggest_choice_card=suggest_card,
        choice_card_intent=card_intent,
        rule_triggered=False,
    )


def _heuristic_fallback(user_text: str) -> RouteDecision:
    text = (user_text or "").strip()
    if any(k in text for k in ("纠结", "选专业", "考研", "考公", "工作", "决定", "怎么选", "要不要")):
        return RouteDecision(
            risk_level="none",
            mode="decide",
            user_emotion="纠结",
            mood_tag="thoughtful",
            need_memory=True,
            suggest_choice_card=False,
        )
    if any(k in text for k in ("开心", "哈哈", "好消息", "成功", "通过了", "早安", "晚安", "你好")):
        return RouteDecision(
            risk_level="none",
            mode="daily",
            user_emotion="轻松",
            mood_tag="lively",
            need_memory=True,
            suggest_choice_card=False,
        )
    if any(k in text for k in ("内耗", "想不通", "理一理", "焦虑", "为什么我总是")):
        return RouteDecision(
            risk_level="none",
            mode="unpack",
            user_emotion="内耗",
            mood_tag="thoughtful",
            need_memory=True,
            suggest_choice_card=False,
        )
    return RouteDecision(
        risk_level="none",
        mode="empathy",
        user_emotion="倾诉",
        mood_tag="warm",
        need_memory=True,
        suggest_choice_card=False,
    )

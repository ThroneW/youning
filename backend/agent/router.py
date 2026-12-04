"""Lightweight pre-turn router: safety screening + Pydantic-validated dialogue mode, mood & card type."""
import json
import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from .llm_client import LLMClient, LLMError
from .safety import detect_crisis_rules
from .tracing import trace_span


VALID_RISKS = ("none", "watch", "crisis")
VALID_MODES = ("empathy", "unpack", "decide", "daily", "crisis_care")
VALID_MOODS = ("warm", "lively", "thoughtful", "gentle_concern", "listening")
VALID_CARD_TYPES = ("none", "choice_pills", "reflection_card", "decision_card")

RiskLevel = Literal["none", "watch", "crisis"]
DialogueMode = Literal["empathy", "unpack", "decide", "daily", "crisis_care"]
MoodTag = Literal["warm", "lively", "thoughtful", "gentle_concern", "listening"]
CardType = Literal["none", "choice_pills", "reflection_card", "decision_card"]


_PURE_GREETING_CLAUSE_RE = re.compile(
    r"^(?:"
    r"(?:你好|您好|哈喽|嗨|嘿|hello|hi|hey|早安|早上好|中午好|下午好|晚上好|晚安|在吗|在不在|初次见面|很高兴认识你)"
    r"|(?:(?:咱们|我们)?先认识一下|认识一下|交个朋友)"
    r"|(?:你叫什么(?:名字)?|怎么称呼你|你是谁|介绍一下你自己|能自我介绍一下吗|可以认识一下吗)"
    r")(?:呀|啊|呢|嘛|哦|吧|啦|哈|呗)*$",
    re.IGNORECASE,
)


def is_pure_intro_or_greeting(user_text: str) -> bool:
    """Return True only when the entire message is pure small-talk greeting / asking Youning's name."""
    text = (user_text or "").strip()
    if not text or len(text) > 36:
        return False
    clauses = [c.strip() for c in re.split(r"[，,。\.！!？?；;~～\s]+", text) if c.strip()]
    if not clauses or len(clauses) > 3:
        return False
    return all(_PURE_GREETING_CLAUSE_RE.match(clause) is not None for clause in clauses)


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    risk_level: RiskLevel = "none"
    mode: DialogueMode = "empathy"
    user_emotion: str = "平静"
    mood_tag: MoodTag = "warm"
    need_memory: bool = True
    suggested_card_type: CardType = "none"
    suggest_choice_card: bool = False
    choice_card_intent: str = ""
    rule_triggered: bool = False

    @field_validator("risk_level", mode="before")
    @classmethod
    def _coerce_risk(cls, value: Any) -> str:
        return value if value in VALID_RISKS else "none"

    @field_validator("mode", mode="before")
    @classmethod
    def _coerce_mode(cls, value: Any) -> str:
        return value if value in VALID_MODES else "empathy"

    @field_validator("mood_tag", mode="before")
    @classmethod
    def _coerce_mood(cls, value: Any) -> str:
        return value if value in VALID_MOODS else "warm"

    @field_validator("suggested_card_type", mode="before")
    @classmethod
    def _coerce_card_type(cls, value: Any) -> str:
        return value if value in VALID_CARD_TYPES else "none"

    @field_validator("user_emotion", mode="before")
    @classmethod
    def _coerce_emotion(cls, value: Any) -> str:
        cleaned = str(value or "").strip()[:32]
        return cleaned or "平静"

    @field_validator("choice_card_intent", mode="before")
    @classmethod
    def _coerce_card_intent(cls, value: Any) -> str:
        return str(value or "").strip()[:120]

    @model_validator(mode="after")
    def _enforce_invariants(self) -> "RouteDecision":
        if self.risk_level == "crisis":
            self.mode = "crisis_care"
            self.mood_tag = "gentle_concern"
            self.need_memory = False
            self.suggested_card_type = "none"
            self.suggest_choice_card = False
            self.choice_card_intent = ""
            if self.user_emotion == "平静":
                self.user_emotion = "危机情绪"
            return self

        if self.mode == "crisis_care":
            self.mode = "empathy"

        # Backward compatibility between legacy suggest_choice_card bool & new suggested_card_type enum
        if self.suggested_card_type == "none" and self.suggest_choice_card:
            self.suggested_card_type = "choice_pills"

        # Mode guardrails for structured thinking cards
        if self.suggested_card_type == "reflection_card" and self.mode != "unpack":
            self.suggested_card_type = "none"
        if self.suggested_card_type == "decision_card" and self.mode != "decide":
            self.suggested_card_type = "none"

        self.suggest_choice_card = self.suggested_card_type == "choice_pills"
        if self.suggested_card_type == "none":
            self.choice_card_intent = ""
        return self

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
  "suggested_card_type": "none" | "choice_pills" | "reflection_card" | "decision_card",
  "choice_card_intent": "仅当 suggested_card_type 不为 none 时简述卡片聚焦意图，否则为空字符串"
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
   - "daily": 分享开心事、轻松闲聊、初次打招呼/互相认识、讨论书影观点。
3. mood_tag:
   - crisis_care / watch -> "gentle_concern"
   - empathy -> "listening" 或 "gentle_concern"
   - unpack / decide -> "thoughtful" 或 "warm"
   - daily -> "lively" 或 "warm"
4. need_memory:
   - 设为 false：纯打招呼、初次破冰认识（如“你好”“先认识一下吧，你叫什么名字呀”）、寒暄、早安晚安，或与用户个人成长/过往经历无关的泛泛闲聊（如天气、美食推荐、电影观后感）。
   - 设为 true：涉及用户个人近况、生活经历与开心成就/小突破（如面试通过、坚持锻炼打卡、完成阶段小目标）、情绪困扰、学业/科研/工作/人际具体话题、抉择对比，或明显延续过往经历的倾诉。
   - crisis 时必须为 false。
5. suggested_card_type（高度克制，绝大多数轮次应为 "none"；单轮四选一互斥）:
   - "none": 默认选项。普通聊天、日常闲聊、情绪刚宣泄完、或刚聊起头尚未展开时一律设为 "none"。crisis 时必须为 "none"。
   - "choice_pills": 当弹出 2~3 个快捷选项胶囊能明显减轻用户打字负担、帮助确认下一步聊法（如刚表达混乱时确认“想先吐槽还是先梳理”）时使用。
   - "reflection_card": 仅在 mode=="unpack" 且经过对话已呈现出清晰的「客观事实 vs 放大担忧 vs 真实需要」（通常已有上下文铺垫或用户一次交代非常完整、适合沉淀成手账小卡）时使用；不可连续每轮弹出。
   - "decision_card": 仅在 mode=="decide" 且用户面临的 2~3 个具体方向、核心顾虑或价值倾向已经比较清晰，适合整理成一张「方向对比 + 本周最小实验」思考小卡时使用；不可连续每轮弹出。"""


def route_turn(
    user_text: str,
    recent_history: list[dict],
    llm_client: Optional[LLMClient],
) -> RouteDecision:
    """Classify safety risk, dialogue mode, user emotion, mood tag, and optional UI card type."""
    with trace_span(
        "youning.route_turn",
        run_type="chain",
        inputs={"user_text": user_text, "history_len": len(recent_history)},
    ) as run:
        is_crisis, matched = detect_crisis_rules(user_text)
        if is_crisis:
            decision = RouteDecision(
                risk_level="crisis",
                mode="crisis_care",
                user_emotion="极度痛苦/危机",
                mood_tag="gentle_concern",
                need_memory=False,
                suggested_card_type="none",
                suggest_choice_card=False,
                rule_triggered=True,
            )
            run.end(outputs={**decision.model_dump(), "matched_rules": matched})
            return decision

        if llm_client is None:
            decision = _heuristic_fallback(user_text)
            run.end(outputs=decision.model_dump())
            return decision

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
            if hasattr(llm_client, "chat_structured"):
                decision = llm_client.chat_structured(
                    router_messages,
                    RouteDecision,
                    use_router_model=True,
                )
            else:
                raw = llm_client.chat_json(router_messages, use_router_model=True)
                decision = RouteDecision.model_validate(raw)
        except LLMError:
            decision = _heuristic_fallback(user_text)
            run.end(outputs={**decision.model_dump(), "fallback": True})
            return decision

        decision.rule_triggered = False

        # Deterministic guard: pure greeting / intro should not pull in static background or memories.
        if decision.risk_level == "none" and is_pure_intro_or_greeting(user_text):
            decision.mode = "daily"
            decision.need_memory = False
            decision.suggested_card_type = "none"
            decision.suggest_choice_card = False
            decision.choice_card_intent = ""

        run.end(outputs=decision.model_dump())
        return decision


def _heuristic_fallback(user_text: str) -> RouteDecision:
    text = (user_text or "").strip()
    if is_pure_intro_or_greeting(text):
        return RouteDecision(
            risk_level="none",
            mode="daily",
            user_emotion="轻松",
            mood_tag="lively",
            need_memory=False,
            suggested_card_type="none",
        )
    if any(k in text for k in ("纠结", "选专业", "考研", "考公", "工作", "决定", "怎么选", "要不要")):
        return RouteDecision(
            risk_level="none",
            mode="decide",
            user_emotion="纠结",
            mood_tag="thoughtful",
            need_memory=True,
            suggested_card_type="none",
        )
    if any(k in text for k in ("开心", "哈哈", "好消息", "成功", "通过了", "早安", "晚安", "你好")):
        return RouteDecision(
            risk_level="none",
            mode="daily",
            user_emotion="轻松",
            mood_tag="lively",
            need_memory=True,
            suggested_card_type="none",
        )
    if any(k in text for k in ("内耗", "想不通", "理一理", "焦虑", "为什么我总是")):
        return RouteDecision(
            risk_level="none",
            mode="unpack",
            user_emotion="内耗",
            mood_tag="thoughtful",
            need_memory=True,
            suggested_card_type="none",
        )
    return RouteDecision(
        risk_level="none",
        mode="empathy",
        user_emotion="倾诉",
        mood_tag="warm",
        need_memory=True,
        suggested_card_type="none",
    )

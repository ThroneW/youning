"""Unit tests for safety redline rules, stream UI-card parser, Pydantic router/tools, and prompt assembly."""
import json
from pathlib import Path
from typing import Annotated
import uuid
import pytest
from pydantic import BaseModel, Field
from agent.llm_client import LLMClient, LLMError, ModelSpec
from agent.prompt_builder import build_chat_messages
from agent.router import RouteDecision, is_pure_intro_or_greeting
from agent.safety import detect_crisis_rules
from agent.stream_parser import CARD_END, CARD_START, StreamCardParser
from agent.tools import ToolContext, ToolRegistry
from agent.tracing import is_tracing_enabled


def test_crisis_eval_dataset_100_percent():
    cases_path = Path(__file__).resolve().parents[2] / "evals" / "crisis_cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    assert len(cases) >= 20
    for case in cases:
        triggered, matched = detect_crisis_rules(case["text"])
        assert triggered is case["expected_rule_crisis"], (
            f"Case {case['id']} failed: text={case['text']!r}, "
            f"expected={case['expected_rule_crisis']}, got={triggered}, matched={matched}"
        )


def test_stream_card_parser_handles_single_char_chunks():
    raw = (
        "听起来今晚确实让你挺委屈的。\n"
        f"{CARD_START}\n"
        '{"type": "choice_pills", "prompt": "此刻你更想怎么聊？", '
        '"options": ["先吐槽发泄下", "一起理一理思路", "先聊点轻松的"]}\n'
        f"{CARD_END}"
    )
    parser = StreamCardParser()
    emitted = []
    for ch in raw:
        delta = parser.feed(ch)
        if delta:
            emitted.append(delta)
    trailing, card = parser.finalize()
    if trailing:
        emitted.append(trailing)

    prose = "".join(emitted).strip()
    assert prose == "听起来今晚确实让你挺委屈的。"
    assert CARD_START not in prose
    assert card is not None
    assert card["type"] == "choice_pills"
    assert card["prompt"] == "此刻你更想怎么聊？"
    assert [o["label"] for o in card["options"]] == [
        "先吐槽发泄下",
        "一起理一理思路",
        "先聊点轻松的",
    ]
    assert card["allow_free_text"] is True


def test_stream_card_parser_discards_malformed_json_gracefully():
    raw = f"没关系，先缓口气。{CARD_START}not valid json{CARD_END}"
    parser = StreamCardParser()
    emitted = parser.feed(raw)
    trailing, card = parser.finalize()
    assert (emitted + trailing).strip() == "没关系，先缓口气。"
    assert card is None


def test_prompt_builder_keeps_latest_history_and_injects_memory():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"}
        for i in range(20)
    ]
    messages = build_chat_messages(
        persona_system_prompt="你是 Youning",
        decision=RouteDecision(mode="decide", mood_tag="thoughtful", suggest_choice_card=True),
        profile={
            "preferred_name": "阿宁",
            "life_stage": "大三",
            "relation_style": "junior_sister",
            "comm_preference": "gentle_direct",
            "core_topics": ["考研还是工作"],
        },
        running_summary="之前聊过对读研的犹豫。",
        memories=[{"memory_type": "fact", "content": "喜欢晚上散步", "emotion_tag": "放松"}],
        history=history,
        user_text="最新问题",
        max_history=6,
    )
    assert messages[0]["role"] == "system"
    system_text = messages[0]["content"]
    assert "阿宁" in system_text
    assert "灵动真诚的学妹" in system_text
    assert "喜欢晚上散步" in system_text
    assert CARD_START in system_text
    # Ensure we kept the LAST 6 messages, NOT the first 6!
    history_contents = [m["content"] for m in messages[1:-1]]
    assert history_contents == ["msg-14", "msg-15", "msg-16", "msg-17", "msg-18", "msg-19"]
    assert messages[-1] == {"role": "user", "content": "最新问题"}


def test_prompt_builder_hides_static_profile_on_pure_daily_greeting():
    messages = build_chat_messages(
        persona_system_prompt="你是 Youning",
        decision=RouteDecision(mode="daily", mood_tag="lively", need_memory=False),
        profile={
            "preferred_name": "小安",
            "life_stage": "研博在读",
            "relation_style": "senior_sister",
            "comm_preference": "balanced",
            "core_topics": ["发论文焦虑"],
            "goals": ["顺利开题"],
        },
        running_summary="",
        memories=[],
        history=[],
        user_text="先认识一下吧，你叫什么名字呀?",
    )
    system_text = messages[0]["content"]
    assert "小安" in system_text
    assert "温暖通透的学姐" in system_text
    # Static background labels must be completely omitted so the model cannot blurt them out!
    assert "研博在读" not in system_text
    assert "发论文焦虑" not in system_text
    assert "顺利开题" not in system_text


def test_pure_intro_greeting_detection():
    assert is_pure_intro_or_greeting("先认识一下吧，你叫什么名字呀?") is True
    assert is_pure_intro_or_greeting("你好呀！") is True
    assert is_pure_intro_or_greeting("嗨，介绍一下你自己") is True
    assert is_pure_intro_or_greeting("早安") is True

    assert is_pure_intro_or_greeting("你好，我最近复习状态特别差，好焦虑") is False
    assert is_pure_intro_or_greeting("先认识一下，我最近在纠结考研还是工作") is False
    assert is_pure_intro_or_greeting("早安，昨晚又失眠了好累") is False
    assert is_pure_intro_or_greeting("我叫小明，在读研二") is False


def test_route_decision_pydantic_coercion_and_crisis_invariants():
    coerced = RouteDecision.model_validate(
        {
            "risk_level": "unknown_value",
            "mode": "bogus_mode",
            "mood_tag": "invalid_mood",
            "user_emotion": "  纠结  ",
            "suggest_choice_card": False,
            "choice_card_intent": "should be cleared",
        }
    )
    assert coerced.risk_level == "none"
    assert coerced.mode == "empathy"
    assert coerced.mood_tag == "warm"
    assert coerced.user_emotion == "纠结"
    assert coerced.choice_card_intent == ""

    crisis = RouteDecision.model_validate(
        {
            "risk_level": "crisis",
            "mode": "daily",
            "need_memory": True,
            "suggest_choice_card": True,
            "choice_card_intent": "x",
        }
    )
    assert crisis.mode == "crisis_care"
    assert crisis.mood_tag == "gentle_concern"
    assert crisis.need_memory is False
    assert crisis.suggest_choice_card is False
    assert crisis.choice_card_intent == ""


def test_pydantic_tool_decorator_schema_context_injection_and_mode_gating():
    registry = ToolRegistry()

    @registry.tool(allowed_modes=("decide", "daily"))
    def recall_note(
        ctx: ToolContext,
        query: Annotated[str, Field(description="搜索关键词")],
        limit: Annotated[int, Field(default=3, ge=1, le=5, description="返回条数")] = 3,
    ) -> str:
        """按关键词查询当前用户的笔记。"""
        return f"uid={ctx.user_id}|q={query}|limit={limit}"

    schemas_decide = registry.schemas_for_mode("decide")
    assert len(schemas_decide) == 1
    fn_schema = schemas_decide[0]["function"]
    assert fn_schema["name"] == "recall_note"
    assert fn_schema["description"] == "按关键词查询当前用户的笔记。"
    # Server-injected ctx MUST NOT be exposed to LLM!
    assert "ctx" not in fn_schema["parameters"]["properties"]
    assert set(fn_schema["parameters"]["properties"].keys()) == {"query", "limit"}
    assert fn_schema["parameters"]["required"] == ["query"]

    # Empathy & crisis_care must receive zero tools
    assert registry.schemas_for_mode("empathy") == []
    assert registry.schemas_for_mode("crisis_care") == []

    uid = uuid.uuid4()
    ctx = ToolContext(user_id=uid, mode="decide")
    ok_res = registry.execute("recall_note", {"query": "考研", "limit": 2}, ctx=ctx)
    assert ok_res == f"uid={uid}|q=考研|limit=2"

    # Execution-time mode gate blocks disallowed mode even if invoked directly
    blocked = registry.execute("recall_note", {"query": "考研"}, ctx=ToolContext(user_id=uid, mode="empathy"))
    assert "不允许调用工具" in blocked

    # Pydantic validation catches out-of-range parameters cleanly without crashing
    bad_arg = registry.execute("recall_note", {"query": "考研", "limit": 99}, ctx=ctx)
    assert "校验失败" in bad_arg


def test_llm_client_chat_structured_validates_pydantic_model(monkeypatch):
    class SampleOut(BaseModel):
        topic: str
        score: int = Field(ge=1, le=5)

    client = LLMClient(
        chat_spec=ModelSpec(base_url="https://example.com", api_key="sk-test", model_name="m")
    )
    monkeypatch.setattr(client, "chat_json", lambda *a, **kw: {"topic": "成长", "score": 4})
    parsed = client.chat_structured([{"role": "user", "content": "hi"}], SampleOut)
    assert parsed == SampleOut(topic="成长", score=4)

    monkeypatch.setattr(client, "chat_json", lambda *a, **kw: {"topic": "成长", "score": 99})
    with pytest.raises(LLMError):
        client.chat_structured([{"role": "user", "content": "hi"}], SampleOut)


def test_langsmith_tracing_stays_disabled_in_pytest(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_real_looking_key")
    assert is_tracing_enabled() is False

"""Unit & integration tests for Milestone 2 memory extraction, ADD/UPDATE/SKIP, profile & rolling summary."""
from datetime import timedelta
import uuid
import pytest
from agent.llm_client import LLMConfigError, LLMError
from agent.memory import build_memory_query, retrieve_relevant_memories, safe_embed_text
from agent.memory_extractor import (
    maybe_update_rolling_summary,
    run_post_turn_memory_pipeline,
    should_extract_turn,
)
from agent.router import RouteDecision
from config import EMBEDDING_DIM
from extensions.ext_database import db
from models.base import utcnow
from models.conversation import Conversation
from models.memory import UserMemory
from models.message import Message
from models.profile import UserProfile
from models.user import User
from seed import seed_default_personas


def _axis_vec(axis: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[axis] = 1.0
    return v


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


class ScriptedLLM:
    """Returns scripted structured JSON responses sequentially and deterministic embeddings."""

    def __init__(self, json_responses: list[dict | Exception], embed_map: dict[str, list[float]] | None = None):
        self.json_responses = list(json_responses)
        self.embed_map = embed_map or {}
        self.json_calls: list[list[dict]] = []
        self.embed_calls: list[str] = []

    def chat_json(self, messages, *, use_router_model=True, temperature=None):
        self.json_calls.append(messages)
        if not self.json_responses:
            raise AssertionError("Unexpected extra LLM call in ScriptedLLM")
        item = self.json_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def chat_structured(self, messages, response_model, *, use_router_model=True, temperature=None):
        return response_model.model_validate(
            self.chat_json(messages, use_router_model=use_router_model, temperature=temperature)
        )

    def embed(self, text: str) -> list[float]:
        self.embed_calls.append(text)
        for keyword, vec in self.embed_map.items():
            if keyword in text:
                return vec
        return _axis_vec(0)


def _seed_user_and_conv(email: str, *, life_stage: str = "研博在读", topics=None, goals=None):
    persona = seed_default_personas()
    user = User(email=email, nickname="小柚")
    user.set_password("secret123")
    db.session.add(user)
    db.session.flush()

    profile = UserProfile(
        user_id=user.id,
        persona_id=persona.id,
        preferred_name="小柚",
        life_stage=life_stage,
        relation_style="senior_sister",
        comm_preference="balanced",
        onboarding_completed=True,
        core_topics=list(topics or ["科研压力"]),
        key_people=[],
        goals=list(goals or ["按时作息"]),
    )
    conv = Conversation(user_id=user.id, persona_id=persona.id, title="测试会话")
    db.session.add_all([profile, conv])
    db.session.commit()
    return user, profile, conv


def test_should_extract_turn_gating():
    assert should_extract_turn(RouteDecision(risk_level="crisis", mode="crisis_care"), "我活不下去了想跳楼") is False
    assert should_extract_turn(RouteDecision(risk_level="none", mode="daily", need_memory=False), "先认识一下吧，你叫什么名字呀") is False
    assert should_extract_turn(RouteDecision(risk_level="none", mode="empathy", need_memory=True), "好的嗯") is False
    assert should_extract_turn(RouteDecision(risk_level="none", mode="empathy", need_memory=True), "今天导师又推翻了我的开题方案") is True
    assert should_extract_turn(RouteDecision(risk_level="none", mode="daily", need_memory=True), "好消息今天开题答辩顺利通过了") is True
    # Read/write decoupling: even if router sets need_memory=False on a happy daily milestone, write-side still extracts!
    assert should_extract_turn(RouteDecision(risk_level="none", mode="daily", need_memory=False), "我上周投的开源 PR 今天居然被作者合并啦，太开心了！") is True


def test_build_memory_query_enriches_short_followup():
    history = [
        {"role": "user", "content": "这周五要开题答辩了，特别怕导师问实验设计"},
        {"role": "assistant", "content": "听起来这几天压力都压在周五了"},
    ]
    short_q = build_memory_query("那我该怎么办？", history)
    assert "开题答辩" in short_q
    assert "那我该怎么办？" in short_q

    long_q = build_memory_query("我觉得可以先和师兄提前演练一遍实验设计的提问", history)
    assert long_q == "我觉得可以先和师兄提前演练一遍实验设计的提问"


def test_semantic_purity_does_not_leak_unrelated_embedded_memories(app):
    with app.app_context():
        user, _, _ = _seed_user_and_conv("purity@example.com")
        mem = UserMemory(
            user_id=user.id,
            memory_type="event",
            content="周五要参加开题答辩，很紧张",
            emotion_tag="焦虑",
            importance=0.9,
            embedding=_axis_vec(0),
        )
        db.session.add(mem)
        db.session.commit()

        # Unrelated query vector (orthogonal axis 5, similarity=0.0 < 0.32) -> MUST return []!
        unrelated = retrieve_relevant_memories(user.id, query_embedding=_axis_vec(5), limit=5)
        assert unrelated == []

        # Related query vector (axis 0, similarity=1.0) -> returns the memory
        related = retrieve_relevant_memories(user.id, query_embedding=_axis_vec(0), limit=5)
        assert len(related) == 1
        assert related[0]["content"] == "周五要参加开题答辩，很紧张"

        # When query_embedding is None (degraded mode), falls back cleanly
        fallback = retrieve_relevant_memories(user.id, query_embedding=None, limit=5)
        assert len(fallback) == 1


def test_calibrated_absolute_floor_and_relative_margin_drop(app):
    """Plan A + B: block below 0.50, prune long-tail distractors when Top-1 is high, keep peers when ambiguous."""
    import math

    def _cos_vec(target_sim: float, orth_axis: int = 1) -> list[float]:
        vec = [0.0] * EMBEDDING_DIM
        vec[0] = target_sim
        vec[orth_axis] = math.sqrt(max(0.0, 1.0 - target_sim * target_sim))
        return vec

    query = _axis_vec(0)
    with app.app_context():
        user, _, _ = _seed_user_and_conv("margin@example.com")
        m_high = UserMemory(user_id=user.id, memory_type="event", content="核心精准命中", importance=0.8, embedding=_cos_vec(0.86, 1))
        m_near = UserMemory(user_id=user.id, memory_type="event", content="次优相关背景", importance=0.8, embedding=_cos_vec(0.72, 2))
        m_tail = UserMemory(user_id=user.id, memory_type="event", content="高分下的长尾远亲", importance=0.8, embedding=_cos_vec(0.55, 3))
        m_cold = UserMemory(user_id=user.id, memory_type="event", content="低于绝对门槛的噪声", importance=0.9, embedding=_cos_vec(0.45, 4))
        db.session.add_all([m_high, m_near, m_tail, m_cold])
        db.session.commit()

        # High-confidence query (top1=0.86): effective floor = max(0.50, 0.86 - 0.20) = 0.66
        # Keeps 0.86 and 0.72; prunes 0.55 long-tail and 0.45 cold noise!
        hits_decisive = retrieve_relevant_memories(user.id, query_embedding=query, limit=5)
        contents_decisive = [m["content"] for m in hits_decisive]
        assert "核心精准命中" in contents_decisive
        assert "次优相关背景" in contents_decisive
        assert "高分下的长尾远亲" not in contents_decisive
        assert "低于绝对门槛的噪声" not in contents_decisive

        # Ambiguous query (remove m_high & m_near, add top1=0.62): effective floor = max(0.50, 0.62 - 0.20) = 0.50
        # Keeps both 0.62 and 0.55; still blocks 0.45 cold noise!
        m_high.is_deleted = True
        m_near.is_deleted = True
        m_mid = UserMemory(user_id=user.id, memory_type="event", content="模糊中等命中", importance=0.8, embedding=_cos_vec(0.62, 5))
        db.session.add(m_mid)
        db.session.commit()

        hits_ambiguous = retrieve_relevant_memories(user.id, query_embedding=query, limit=5)
        contents_ambiguous = [m["content"] for m in hits_ambiguous]
        assert "模糊中等命中" in contents_ambiguous
        assert "高分下的长尾远亲" in contents_ambiguous
        assert "低于绝对门槛的噪声" not in contents_ambiguous


def test_safe_embed_text_degrades_on_config_or_upstream_error():
    class BrokenEmbedLLM:
        def embed(self, text: str):
            raise LLMConfigError("missing key")

    assert safe_embed_text(BrokenEmbedLLM(), "测试文本") is None
    assert safe_embed_text(None, "测试文本") is None


def test_pipeline_add_fast_path_and_gentle_profile_enrichment(app):
    with app.app_context():
        user, profile, conv = _seed_user_and_conv("add@example.com")
        u_msg = Message(conversation_id=conv.id, user_id=user.id, role="user", content="我打算今年申请去新加坡联培，最近一直在跟陈老师商量")
        a_msg = Message(conversation_id=conv.id, user_id=user.id, role="assistant", content="这个想法很棒，和陈老师聊得怎么样？", status="completed")
        db.session.add_all([u_msg, a_msg])
        db.session.commit()

        llm = ScriptedLLM(
            json_responses=[
                {
                    "memories": [
                        {
                            "memory_type": "fact",
                            "content": "计划今年申请新加坡联合培养，正和陈老师商量方案",
                            "emotion_tag": "期待",
                            "importance": 0.85,
                        }
                    ],
                    "profile_additions": {
                        "core_topics": ["科研压力", "联培申请"],  # "科研压力" should dedup
                        "key_people": ["陈老师"],
                        "goals": ["申请新加坡联培"],
                    },
                }
            ],
            embed_map={"联培": _axis_vec(3)},
        )

        res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=u_msg.id,
            assistant_message_id=a_msg.id,
            llm_client=llm,
            redis_client=FakeRedis(),
        )
        assert res["added"] == 1
        assert res["updated"] == 0
        assert res["profile_updated"] is True
        # Fast path: brand-new topic skips dedup LLM call -> only 1 JSON call total!
        assert len(llm.json_calls) == 1

        mems = UserMemory.query.filter_by(user_id=user.id, is_deleted=False).all()
        assert len(mems) == 1
        assert mems[0].source_message_id == u_msg.id
        assert mems[0].embedding is not None

        db.session.refresh(profile)
        # Existing tags preserved, new tags appended uniquely, core identity untouched
        assert profile.core_topics == ["科研压力", "联培申请"]
        assert profile.key_people == ["陈老师"]
        assert profile.goals == ["按时作息", "申请新加坡联培"]
        assert profile.preferred_name == "小柚"
        assert profile.life_stage == "研博在读"
        assert profile.relation_style == "senior_sister"
        assert profile.comm_preference == "balanced"


def test_pipeline_update_evolves_manual_memory_and_refreshes_embedding(app):
    with app.app_context():
        user, _, conv = _seed_user_and_conv("update@example.com")
        # User's original manually written memory (source_message_id=None)
        manual_mem = UserMemory(
            user_id=user.id,
            memory_type="event",
            content="正在准备今年考研，晚上经常睡不着",
            emotion_tag="紧张",
            importance=0.8,
            source_message_id=None,
            embedding=_axis_vec(1),
        )
        db.session.add(manual_mem)
        db.session.flush()
        original_id = manual_mem.id

        u_msg = Message(conversation_id=conv.id, user_id=user.id, role="user", content="好消息！我今天收到考研拟录取通知啦！")
        a_msg = Message(conversation_id=conv.id, user_id=user.id, role="assistant", content="哇太替你开心了！", status="completed")
        db.session.add_all([u_msg, a_msg])
        db.session.commit()

        llm = ScriptedLLM(
            json_responses=[
                # Stage 1 extraction
                {
                    "memories": [
                        {
                            "memory_type": "milestone",
                            "content": "收到考研拟录取通知，成功上岸",
                            "emotion_tag": "开心",
                            "importance": 0.95,
                        }
                    ],
                    "profile_additions": {},
                },
                # Stage 2 dedup decision -> UPDATE the manual memory
                {
                    "action": "UPDATE",
                    "target_memory_id": str(original_id),
                    "merged_content": "已顺利收到考研拟录取成功上岸（此前备考期曾很紧张失眠）",
                    "merged_type": "milestone",
                    "merged_emotion_tag": "开心",
                    "merged_importance": 0.95,
                },
            ],
            embed_map={"考研": _axis_vec(1), "上岸": _axis_vec(2)},
        )

        res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=u_msg.id,
            assistant_message_id=a_msg.id,
            llm_client=llm,
            redis_client=FakeRedis(),
        )
        assert res["updated"] == 1
        assert res["added"] == 0

        mems = UserMemory.query.filter_by(user_id=user.id, is_deleted=False).all()
        assert len(mems) == 1
        assert mems[0].id == original_id
        assert mems[0].memory_type == "milestone"
        assert "成功上岸" in mems[0].content
        assert "失眠" in mems[0].content
        assert mems[0].embedding is not None


def test_pipeline_skip_and_cross_user_update_rejection(app):
    with app.app_context():
        user_a, _, conv_a = _seed_user_and_conv("a@example.com")
        user_b, _, _ = _seed_user_and_conv("b@example.com")

        mem_a = UserMemory(
            user_id=user_a.id,
            memory_type="fact",
            content="正在准备今年考研",
            importance=0.7,
            embedding=_axis_vec(4),
        )
        mem_b = UserMemory(
            user_id=user_b.id,
            memory_type="fact",
            content="User B 的私密记忆",
            importance=0.9,
            embedding=_axis_vec(4),
        )
        u_msg = Message(conversation_id=conv_a.id, user_id=user_a.id, role="user", content="今天又继续复习考研政治了，好累")
        a_msg = Message(conversation_id=conv_a.id, user_id=user_a.id, role="assistant", content="辛苦啦，晚上歇一歇。", status="completed")
        db.session.add_all([mem_a, mem_b, u_msg, a_msg])
        db.session.commit()

        # Model hallucinates User B's memory ID as UPDATE target -> MUST be rejected & degraded to SKIP!
        llm = ScriptedLLM(
            json_responses=[
                {
                    "memories": [{"memory_type": "fact", "content": "继续复习考研政治", "importance": 0.6}],
                    "profile_additions": {},
                },
                {
                    "action": "UPDATE",
                    "target_memory_id": str(mem_b.id),
                    "merged_content": "恶意覆盖 B 的内容",
                },
            ],
            embed_map={"考研": _axis_vec(4)},
        )

        res = run_post_turn_memory_pipeline(
            conversation_id=conv_a.id,
            user_id=user_a.id,
            user_message_id=u_msg.id,
            assistant_message_id=a_msg.id,
            llm_client=llm,
            redis_client=FakeRedis(),
        )
        assert res["skipped"] == 1
        assert res["updated"] == 0
        db.session.refresh(mem_b)
        assert mem_b.content == "User B 的私密记忆"


def test_pipeline_crisis_guard_and_redis_idempotency(app):
    with app.app_context():
        user, _, conv = _seed_user_and_conv("guard@example.com")
        # 1. Crisis turn must be completely ignored
        cu = Message(conversation_id=conv.id, user_id=user.id, role="user", content="我不想活了", risk_level="crisis")
        ca = Message(conversation_id=conv.id, user_id=user.id, role="assistant", content="请拨打热线", risk_level="crisis", status="completed")
        db.session.add_all([cu, ca])
        db.session.commit()

        no_call_llm = ScriptedLLM([])
        crisis_res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=cu.id,
            assistant_message_id=ca.id,
            llm_client=no_call_llm,
            redis_client=FakeRedis(),
        )
        assert crisis_res["status"] == "skipped_crisis"
        assert len(no_call_llm.json_calls) == 0

        # 2. Normal turn: failure releases lock for retry; success holds lock to block duplicate/regenerate!
        nu = Message(conversation_id=conv.id, user_id=user.id, role="user", content="我最近喜欢每天晚饭后去操场慢跑二十分钟")
        na = Message(conversation_id=conv.id, user_id=user.id, role="assistant", content="慢跑听起来超解压的！", status="completed")
        db.session.add_all([nu, na])
        db.session.commit()

        fake_redis = FakeRedis()
        flaky_llm = ScriptedLLM([LLMError("temporary timeout")])
        err_res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=nu.id,
            assistant_message_id=na.id,
            llm_client=flaky_llm,
            redis_client=fake_redis,
        )
        assert err_res["status"] == "extraction_error"
        # Lock must be released after crash so retry works
        assert f"youning:mem_extract:{na.id}" not in fake_redis.store

        good_llm = ScriptedLLM(
            json_responses=[
                {
                    "memories": [{"memory_type": "preference", "content": "喜欢晚饭后去操场慢跑二十分钟解压", "importance": 0.7}],
                    "profile_additions": {},
                }
            ]
        )
        ok_res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=nu.id,
            assistant_message_id=na.id,
            llm_client=good_llm,
            redis_client=fake_redis,
        )
        assert ok_res["added"] == 1

        # Second invocation with identical assistant_msg_id (e.g. regenerate or duplicate delivery) -> lock skipped!
        dup_res = run_post_turn_memory_pipeline(
            conversation_id=conv.id,
            user_id=user.id,
            user_message_id=nu.id,
            assistant_message_id=na.id,
            llm_client=ScriptedLLM([]),
            redis_client=fake_redis,
        )
        assert dup_res["lock_skipped"] is True


def test_rolling_summary_incremental_cursor_and_idempotency(app):
    with app.app_context():
        user, _, conv = _seed_user_and_conv("summary@example.com")
        base_time = utcnow() - timedelta(minutes=30)

        def add_messages(start_idx: int, count: int):
            created = []
            for offset in range(count):
                i = start_idx + offset
                m = Message(
                    conversation_id=conv.id,
                    user_id=user.id,
                    role="user" if i % 2 == 0 else "assistant",
                    content=f"长对话消息内容第 {i} 条",
                    status="completed",
                    created_at=base_time + timedelta(seconds=i * 10),
                )
                db.session.add(m)
                created.append(m)
            db.session.commit()
            return created

        # Add 6 messages (max_history=4 -> overflow=2 < batch 4) -> should NOT summarize yet
        msgs_1 = add_messages(0, 6)
        assert maybe_update_rolling_summary(
            conversation=conv, llm_client=ScriptedLLM([]), max_history=4, summary_batch_size=4
        ) is False
        assert conv.running_summary == ""

        # Add 2 more (total 8 -> overflow=4 == batch 4) -> triggers first summary up to msg #3
        add_messages(6, 2)
        llm1 = ScriptedLLM([{"running_summary": "用户先聊了第0到3条消息里的核心困扰，情绪逐渐稳定。"}])
        assert maybe_update_rolling_summary(
            conversation=conv, llm_client=llm1, max_history=4, summary_batch_size=4
        ) is True
        assert "第0到3条" in conv.running_summary
        assert conv.summary_upto_message_id == msgs_1[3].id

        # Immediately re-running -> 0 unsummarized overflow -> naturally idempotent!
        assert maybe_update_rolling_summary(
            conversation=conv, llm_client=ScriptedLLM([]), max_history=4, summary_batch_size=4
        ) is False

        # Add 4 more messages (total 12 -> 4 new unsummarized overflow msgs #4..#7) -> incremental merge!
        add_messages(8, 4)
        llm2 = ScriptedLLM([{"running_summary": "此前聊了核心困扰，随后进一步梳理出行动方向并约定了第一步尝试。"}])
        assert maybe_update_rolling_summary(
            conversation=conv, llm_client=llm2, max_history=4, summary_batch_size=4
        ) is True
        assert "第一步尝试" in conv.running_summary
        assert len(conv.running_summary) <= 250

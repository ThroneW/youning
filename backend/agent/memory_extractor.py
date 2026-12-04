"""Post-turn memory extraction, ADD/UPDATE/SKIP deduplication, gentle profile enrichment, and rolling summary."""
import json
import logging
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator
from extensions.ext_database import db
from models.base import utcnow
from models.conversation import Conversation
from models.memory import MEMORY_TYPES, UserMemory
from models.message import Message
from models.profile import UserProfile
from .graph_memory import sync_memory_to_graph
from .llm_client import LLMClient, LLMError
from .memory import find_similar_memories, safe_embed_text
from .router import RouteDecision, is_pure_intro_or_greeting
from .tracing import trace_span

logger = logging.getLogger(__name__)

MemoryTypeLiteral = Literal["event", "fact", "preference", "relationship", "milestone"]
MemoryActionLiteral = Literal["ADD", "UPDATE", "SKIP"]

PROFILE_LIMITS = {
    "core_topics": 6,
    "key_people": 6,
    "goals": 5,
}


class CandidateMemory(BaseModel):
    model_config = ConfigDict(extra="ignore")

    memory_type: MemoryTypeLiteral = "event"
    content: str = ""
    emotion_tag: str = ""
    importance: float = 0.65

    @field_validator("memory_type", mode="before")
    @classmethod
    def _coerce_type(cls, value: Any) -> str:
        return value if value in MEMORY_TYPES else "event"

    @field_validator("content", mode="before")
    @classmethod
    def _clean_content(cls, value: Any) -> str:
        return str(value or "").strip()[:300]

    @field_validator("emotion_tag", mode="before")
    @classmethod
    def _clean_emotion(cls, value: Any) -> str:
        return str(value or "").strip()[:64]

    @field_validator("importance", mode="before")
    @classmethod
    def _clamp_importance(cls, value: Any) -> float:
        try:
            num = float(value)
        except (TypeError, ValueError):
            num = 0.65
        return max(0.1, min(1.0, num))


class ProfileAdditions(BaseModel):
    model_config = ConfigDict(extra="ignore")

    core_topics: list[str] = Field(default_factory=list)
    key_people: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)

    @field_validator("core_topics", "key_people", "goals", mode="before")
    @classmethod
    def _clean_tag_list(cls, raw: Any) -> list[str]:
        if not isinstance(raw, list):
            return []
        cleaned: list[str] = []
        for item in raw[:3]:
            text = str(item or "").strip().lstrip("#")[:32]
            if len(text) >= 2:
                cleaned.append(text)
        return cleaned


class MemoryExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    memories: list[CandidateMemory] = Field(default_factory=list)
    profile_additions: ProfileAdditions = Field(default_factory=ProfileAdditions)

    @field_validator("memories", mode="before")
    @classmethod
    def _normalize_memories(cls, raw: Any) -> list[Any]:
        if not isinstance(raw, list):
            return []
        return raw[:2]

    def valid_candidates(self) -> list[CandidateMemory]:
        return [m for m in self.memories if len(m.content) >= 4][:2]


class MemoryDecisionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: MemoryActionLiteral = "SKIP"
    target_memory_id: Optional[str] = None
    merged_content: str = ""
    merged_type: Optional[MemoryTypeLiteral] = None
    merged_emotion_tag: Optional[str] = None
    merged_importance: Optional[float] = None

    @field_validator("action", mode="before")
    @classmethod
    def _coerce_action(cls, value: Any) -> str:
        upper = str(value or "").strip().upper()
        return upper if upper in ("ADD", "UPDATE", "SKIP") else "SKIP"

    @field_validator("target_memory_id", mode="before")
    @classmethod
    def _clean_target_id(cls, value: Any) -> Optional[str]:
        cleaned = str(value or "").strip()
        return cleaned or None

    @field_validator("merged_content", mode="before")
    @classmethod
    def _clean_merged_content(cls, value: Any) -> str:
        return str(value or "").strip()[:300]

    @field_validator("merged_type", mode="before")
    @classmethod
    def _coerce_merged_type(cls, value: Any) -> Optional[str]:
        if value in MEMORY_TYPES:
            return value
        return None

    @field_validator("merged_emotion_tag", mode="before")
    @classmethod
    def _clean_merged_emotion(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return str(value).strip()[:64]

    @field_validator("merged_importance", mode="before")
    @classmethod
    def _clamp_merged_importance(cls, value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return max(0.1, min(1.0, num))


class ConversationSummaryOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    running_summary: str = ""

    @field_validator("running_summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> str:
        return str(value or "").strip()[:250]


EXTRACTOR_SYSTEM_PROMPT = """你是成长陪伴 Agent「Youning（柚宁）」的后台长期记忆整理员。
请阅读最近对话上下文和最新一轮对话，严格输出一个合法 JSON 对象，字段如下：
{
  "memories": [
    {
      "memory_type": "event" | "fact" | "preference" | "relationship" | "milestone",
      "content": "简明、温暖、客观的一句话长期记忆（10~80字）",
      "emotion_tag": "简短中文情绪标签，无明显情绪则为空字符串",
      "importance": 0.1~1.0 的浮点数
    }
  ],
  "profile_additions": {
    "core_topics": ["仅新增尚未在已有档案中的持续关注议题短标签（2~12字）"],
    "key_people": ["仅新增用户明确提到的重要关系人称谓（如 导师/室友小周）"],
    "goals": ["仅新增用户明确表达的近期成长目标（2~16字）"]
  }
}

核心原则（宁缺毋滥）：
1. 大多数普通闲聊、情绪延展、追问、客套寒暄都没有长期记忆价值，请直接输出空数组 `"memories": []` 和空 `profile_additions`。
2. 最多抽取 2 条真正值得跨会话记住的新信息：
   - `event`：重要经历或近期事件（如准备开题答辩、面试受挫、和室友闹矛盾）
   - `fact`：持续成立的个人情况（如在准备申请海外联培、作息偏晚睡）
   - `preference`：稳定偏好与边界（如喜欢晚上散步解压、不喜欢被说教）
   - `relationship`：重要关系人及相处动态
   - `milestone`：值得记住的突破与成长瞬间（如答辩通过、第一次勇敢拒绝）
3. 严禁记录一次性琐事（如“今天午饭吃面”“外面下雨了”），严禁脑补或推断用户未亲口表达的事实，严禁把助手自己的建议当成用户的事实。
4. `profile_additions` 必须极度克制：只有用户明确表露持续关注的议题、重要关系人或清晰目标，且未出现在 `existing_profile_tags` 中时才填入。"""


DEDUP_SYSTEM_PROMPT = """你是成长陪伴 Agent「Youning（柚宁）」的记忆演进决策器。
请将一条「新候选记忆」与当前已有的「相似旧记忆列表」比对，只输出一个合法 JSON 对象：
{
  "action": "ADD" | "UPDATE" | "SKIP",
  "target_memory_id": "仅当 action=='UPDATE' 时填某条相似旧记忆的 id，否则为 null",
  "merged_content": "仅当 action=='UPDATE' 时填融合后的完整记忆内容（10~120字），否则为空字符串",
  "merged_type": "可选，event|fact|preference|relationship|milestone",
  "merged_emotion_tag": "可选，简短情绪标签",
  "merged_importance": 0.1~1.0 可选
}

判定准则：
1. `SKIP`：相似旧记忆已经涵盖该信息且没有实质新进展，或新候选比旧记忆更模糊。
2. `UPDATE`：新候选与某条旧记忆是同一件事/同一偏好/同一关系的**状态推进、结果更新或变化**（例如“正在准备考研”→“考研成功上岸”，“熬夜喝咖啡”→“最近戒咖啡早睡”）。
   - 执行 `UPDATE` 时，**必须保留旧记忆中仍然成立的关键上下文，只融合新进展或修正已过时状态，消除新旧矛盾，不得无故删减有价值细节**。
   - `target_memory_id` 必须严格从传入的 `similar_existing_memories` 的 `id` 中选择。
3. `ADD`：新候选与这些旧记忆虽有语义相近之处，但属于明显独立的新事件或新事实，值得作为单独一条保存。"""


SUMMARY_SYSTEM_PROMPT = """你是成长陪伴 Agent「Youning（柚宁）」的长对话脉络整理员。
请将「此前的对话摘要（可能为空）」与「最新滑出短期窗口的对话记录」增量合并为一份简洁连贯的中文滚动摘要，只输出一个合法 JSON 对象：
{
  "running_summary": "不超过 220 字的第三人称/客观脉络摘要"
}

要求：
1. 保留这场对话的核心背景、用户的真实诉求、情绪起伏以及双方已经理清的共识或约定；
2. 去掉寒暄、重复吐槽和细枝末节，严格控制在 220 字以内；
3. 不编造对话中没有出现过的事实。"""


def should_extract_turn(decision: RouteDecision, user_text: str) -> bool:
    """Fast zero-cost pre-filter before dispatching background memory extraction.

    Decoupled from read-side `need_memory` so happy personal milestones in `daily` mode are not
    silently dropped, while crisis turns, pure greetings/intros, and tiny acks are still blocked.
    """
    if decision.risk_level == "crisis" or decision.mode == "crisis_care":
        return False
    if is_pure_intro_or_greeting(user_text):
        return False
    if len((user_text or "").strip()) < 6:
        return False
    return True


def _merge_unique_tags(existing: list[str], additions: list[str], limit: int) -> tuple[list[str], bool]:
    base = [str(item).strip() for item in (existing or []) if str(item).strip()]
    seen = {item.lower() for item in base}
    merged = list(base)
    changed = False
    for raw in additions:
        tag = str(raw or "").strip().lstrip("#")[:32]
        if not tag or tag.lower() in seen:
            continue
        if len(merged) >= limit:
            break
        merged.append(tag)
        seen.add(tag.lower())
        changed = True
    return merged, changed


def apply_profile_additions(user_id: uuid.UUID, additions: ProfileAdditions) -> bool:
    """Gently append unique tags to core_topics / key_people / goals without deleting or touching core fields."""
    if not (additions.core_topics or additions.key_people or additions.goals):
        return False
    profile = db.session.get(UserProfile, user_id)
    if profile is None:
        return False

    any_changed = False
    for field_name, limit in PROFILE_LIMITS.items():
        incoming = getattr(additions, field_name, []) or []
        if not incoming:
            continue
        current_values = getattr(profile, field_name) or []
        merged, changed = _merge_unique_tags(current_values, incoming, limit=limit)
        if changed:
            setattr(profile, field_name, merged)
            any_changed = True

    if any_changed:
        db.session.commit()
    return any_changed


def _extract_candidates(
    *,
    llm_client: LLMClient,
    recent_history: list[dict],
    user_text: str,
    assistant_text: str,
    existing_profile_tags: dict[str, list[str]],
) -> MemoryExtractionOutput:
    with trace_span(
        "youning.memory_extract",
        run_type="chain",
        inputs={"user_text": user_text[:200], "history_len": len(recent_history)},
    ) as run:
        payload = {
            "recent_context": [
                {"role": m["role"], "content": (m.get("content") or "")[:240]}
                for m in recent_history[-4:]
            ],
            "latest_turn": {
                "user": user_text[:1000],
                "assistant": assistant_text[:600],
            },
            "existing_profile_tags": existing_profile_tags,
        }
        messages = [
            {"role": "system", "content": EXTRACTOR_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = llm_client.chat_structured(
            messages,
            MemoryExtractionOutput,
            use_router_model=True,
        )
        run.end(
            outputs={
                "candidate_count": len(result.valid_candidates()),
                "profile_additions": result.profile_additions.model_dump(),
            }
        )
        return result


def _decide_memory_action(
    *,
    llm_client: LLMClient,
    candidate: CandidateMemory,
    similar: list[tuple[UserMemory, float]],
) -> MemoryDecisionOutput:
    with trace_span(
        "youning.memory_dedup",
        run_type="chain",
        inputs={
            "candidate": candidate.model_dump(),
            "similar_count": len(similar),
        },
    ) as run:
        payload = {
            "candidate_memory": candidate.model_dump(),
            "similar_existing_memories": [
                {
                    "id": str(mem.id),
                    "memory_type": mem.memory_type,
                    "content": mem.content,
                    "emotion_tag": mem.emotion_tag,
                    "importance": mem.importance,
                    "similarity": round(sim, 4),
                }
                for mem, sim in similar
            ],
        }
        messages = [
            {"role": "system", "content": DEDUP_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        decision = llm_client.chat_structured(
            messages,
            MemoryDecisionOutput,
            use_router_model=True,
        )
        run.end(outputs=decision.model_dump())
        return decision


def apply_candidate_memories(
    *,
    user_id: uuid.UUID,
    source_message_id: Optional[uuid.UUID],
    candidates: list[CandidateMemory],
    llm_client: LLMClient,
    dedup_min_similarity: float = 0.40,
) -> dict[str, int]:
    """Embed and persist candidate memories using unified ADD/UPDATE/SKIP deduplication."""
    stats = {"added": 0, "updated": 0, "skipped": 0}
    for candidate in candidates:
        cand_vec = safe_embed_text(llm_client, candidate.content)
        similar = find_similar_memories(
            user_id,
            query_embedding=cand_vec,
            limit=3,
            min_similarity=dedup_min_similarity,
        )

        # Fast path: brand-new topic with no similar existing memories -> ADD directly without extra LLM call.
        if not similar:
            mem = UserMemory(
                user_id=user_id,
                memory_type=candidate.memory_type,
                content=candidate.content,
                emotion_tag=candidate.emotion_tag,
                importance=candidate.importance,
                source_message_id=source_message_id,
                embedding=cand_vec,
            )
            db.session.add(mem)
            db.session.commit()
            sync_memory_to_graph(
                user_id=user_id,
                memory_id=mem.id,
                content=mem.content,
                emotion_tag=mem.emotion_tag,
                memory_type=mem.memory_type,
                llm_client=llm_client,
                replace_existing=False,
            )
            stats["added"] += 1
            continue

        try:
            decision = _decide_memory_action(
                llm_client=llm_client,
                candidate=candidate,
                similar=similar,
            )
        except LLMError as exc:
            logger.warning("Memory dedup decision failed, skipping candidate safely: %s", exc)
            stats["skipped"] += 1
            continue

        if decision.action == "SKIP":
            stats["skipped"] += 1
            continue

        if decision.action == "ADD":
            mem = UserMemory(
                user_id=user_id,
                memory_type=candidate.memory_type,
                content=candidate.content,
                emotion_tag=candidate.emotion_tag,
                importance=candidate.importance,
                source_message_id=source_message_id,
                embedding=cand_vec,
            )
            db.session.add(mem)
            db.session.commit()
            sync_memory_to_graph(
                user_id=user_id,
                memory_id=mem.id,
                content=mem.content,
                emotion_tag=mem.emotion_tag,
                memory_type=mem.memory_type,
                llm_client=llm_client,
                replace_existing=False,
            )
            stats["added"] += 1
            continue

        # action == "UPDATE": strict ownership & candidate-set validation before mutating.
        allowed_targets = {str(mem.id): mem for mem, _ in similar}
        target = allowed_targets.get(decision.target_memory_id or "")
        if (
            target is None
            or target.user_id != user_id
            or target.is_deleted
            or len(decision.merged_content) < 4
        ):
            logger.warning(
                "Rejected invalid UPDATE target_memory_id=%r for user_id=%s; degrading to SKIP.",
                decision.target_memory_id,
                user_id,
            )
            stats["skipped"] += 1
            continue

        target.content = decision.merged_content
        if decision.merged_type:
            target.memory_type = decision.merged_type
        if decision.merged_emotion_tag is not None:
            target.emotion_tag = decision.merged_emotion_tag
        if decision.merged_importance is not None:
            target.importance = decision.merged_importance
        target.happened_at = utcnow()
        if decision.merged_content == candidate.content and cand_vec is not None:
            target.embedding = cand_vec
        else:
            target.embedding = safe_embed_text(llm_client, decision.merged_content)
        db.session.commit()
        sync_memory_to_graph(
            user_id=user_id,
            memory_id=target.id,
            content=target.content,
            emotion_tag=target.emotion_tag,
            memory_type=target.memory_type,
            llm_client=llm_client,
            replace_existing=True,
        )
        stats["updated"] += 1

    return stats


def maybe_update_rolling_summary(
    *,
    conversation: Conversation,
    llm_client: LLMClient,
    max_history: int = 14,
    summary_batch_size: int = 4,
) -> bool:
    """Incrementally merge newly overflowed completed messages into conversation.running_summary."""
    completed_msgs = (
        Message.query.filter_by(
            conversation_id=conversation.id,
            user_id=conversation.user_id,
            status="completed",
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )
    if len(completed_msgs) <= max_history:
        return False

    overflow = completed_msgs[:-max_history]
    unsummarized = overflow
    if conversation.summary_upto_message_id is not None:
        for idx, msg in enumerate(overflow):
            if msg.id == conversation.summary_upto_message_id:
                unsummarized = overflow[idx + 1 :]
                break

    if len(unsummarized) < summary_batch_size:
        return False

    with trace_span(
        "youning.rolling_summary",
        run_type="chain",
        inputs={
            "conversation_id": str(conversation.id),
            "unsummarized_count": len(unsummarized),
            "has_existing_summary": bool(conversation.running_summary),
        },
    ) as run:
        payload = {
            "previous_summary": conversation.running_summary or "",
            "newly_overflowed_messages": [
                {"role": m.role, "content": (m.content or "")[:320]}
                for m in unsummarized
            ],
        }
        messages = [
            {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            out = llm_client.chat_structured(
                messages,
                ConversationSummaryOutput,
                use_router_model=True,
            )
        except LLMError as exc:
            logger.warning("Rolling summary update failed: %s", exc)
            run.end(outputs={"updated": False, "error": str(exc)})
            return False

        if not out.running_summary:
            run.end(outputs={"updated": False, "reason": "empty_summary"})
            return False

        conversation.running_summary = out.running_summary[:250]
        conversation.summary_upto_message_id = unsummarized[-1].id
        db.session.commit()
        run.end(
            outputs={
                "updated": True,
                "summary_len": len(conversation.running_summary),
                "upto_message_id": str(conversation.summary_upto_message_id),
            }
        )
        return True


def _try_acquire_lock(redis_client: Any, key: str, ttl_seconds: int) -> tuple[bool, bool]:
    """Return (proceed, lock_owned). On Redis outage, degrades gracefully to (True, False)."""
    if redis_client is None:
        return True, False
    try:
        acquired = bool(redis_client.set(key, "1", nx=True, ex=ttl_seconds))
        return acquired, acquired
    except Exception as exc:
        logger.warning("Redis lock unavailable for %s, proceeding without lock: %s", key, exc)
        return True, False


def _safe_release_lock(redis_client: Any, key: str) -> None:
    if redis_client is None:
        return
    try:
        redis_client.delete(key)
    except Exception:
        pass


def run_post_turn_memory_pipeline(
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    user_message_id: uuid.UUID,
    assistant_message_id: uuid.UUID,
    llm_client: LLMClient,
    run_extraction: bool = True,
    run_summary: bool = True,
    max_history: int = 14,
    summary_batch_size: int = 4,
    redis_client: Any = None,
) -> dict[str, Any]:
    """Full post-turn asynchronous memory & rolling summary pipeline."""
    result: dict[str, Any] = {
        "status": "ok",
        "added": 0,
        "updated": 0,
        "skipped": 0,
        "profile_updated": False,
        "summary_updated": False,
        "lock_skipped": False,
    }

    with trace_span(
        "youning.memory_pipeline",
        run_type="chain",
        inputs={
            "conversation_id": str(conversation_id),
            "user_id": str(user_id),
            "assistant_message_id": str(assistant_message_id),
            "run_extraction": run_extraction,
            "run_summary": run_summary,
        },
    ) as pipeline_run:
        conversation = Conversation.query.filter_by(id=conversation_id, user_id=user_id).first()
        user_msg = Message.query.filter_by(
            id=user_message_id, conversation_id=conversation_id, user_id=user_id, role="user"
        ).first()
        assistant_msg = Message.query.filter_by(
            id=assistant_message_id,
            conversation_id=conversation_id,
            user_id=user_id,
            role="assistant",
        ).first()

        if conversation is None or user_msg is None or assistant_msg is None:
            result["status"] = "missing_records"
            pipeline_run.end(outputs=result)
            return result

        # Hard safety redline: never extract memories, mutate profile, or summarize crisis turns.
        if assistant_msg.risk_level == "crisis" or user_msg.risk_level == "crisis":
            result["status"] = "skipped_crisis"
            pipeline_run.end(outputs=result)
            return result

        if assistant_msg.status != "completed":
            result["status"] = "skipped_incomplete"
            pipeline_run.end(outputs=result)
            return result

        # Stage 1-3: Memory extraction + dedup + gentle profile additions (idempotent per assistant_msg_id).
        if run_extraction:
            extract_lock_key = f"youning:mem_extract:{assistant_message_id}"
            proceed, lock_owned = _try_acquire_lock(redis_client, extract_lock_key, ttl_seconds=3600)
            if not proceed:
                result["lock_skipped"] = True
            else:
                try:
                    recent_rows = (
                        Message.query.filter_by(
                            conversation_id=conversation_id,
                            user_id=user_id,
                            status="completed",
                        )
                        .filter(Message.created_at < user_msg.created_at)
                        .order_by(Message.created_at.desc())
                        .limit(4)
                        .all()
                    )
                    recent_history = [
                        {"role": m.role, "content": m.content} for m in reversed(recent_rows)
                    ]
                    profile = db.session.get(UserProfile, user_id)
                    existing_tags = {
                        "core_topics": list(profile.core_topics or []) if profile else [],
                        "key_people": list(profile.key_people or []) if profile else [],
                        "goals": list(profile.goals or []) if profile else [],
                    }
                    extracted = _extract_candidates(
                        llm_client=llm_client,
                        recent_history=recent_history,
                        user_text=user_msg.content,
                        assistant_text=assistant_msg.content,
                        existing_profile_tags=existing_tags,
                    )
                    candidates = extracted.valid_candidates()
                    if candidates:
                        stats = apply_candidate_memories(
                            user_id=user_id,
                            source_message_id=user_msg.id,
                            candidates=candidates,
                            llm_client=llm_client,
                        )
                        result["added"] = stats["added"]
                        result["updated"] = stats["updated"]
                        result["skipped"] = stats["skipped"]
                    result["profile_updated"] = apply_profile_additions(
                        user_id, extracted.profile_additions
                    )
                except Exception as exc:
                    if lock_owned:
                        _safe_release_lock(redis_client, extract_lock_key)
                    logger.warning("Memory extraction pipeline error: %s", exc)
                    result["status"] = "extraction_error"

        # Stage 4: Rolling conversation summary (naturally idempotent via DB cursor + short 60s lock).
        if run_summary:
            summary_lock_key = f"youning:conv_summary:{conversation_id}"
            s_proceed, s_owned = _try_acquire_lock(redis_client, summary_lock_key, ttl_seconds=60)
            if s_proceed:
                try:
                    result["summary_updated"] = maybe_update_rolling_summary(
                        conversation=conversation,
                        llm_client=llm_client,
                        max_history=max_history,
                        summary_batch_size=summary_batch_size,
                    )
                finally:
                    if s_owned:
                        _safe_release_lock(redis_client, summary_lock_key)

        pipeline_run.end(outputs=result)
        return result

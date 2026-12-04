"""Chat turn orchestrator: SSE streaming, idempotency, UI choice cards, & disconnect resilience."""
import json
import time
from typing import Iterator, Optional
import uuid
from flask import current_app
from extensions.ext_database import db
from models.base import utcnow
from models.conversation import Conversation
from models.message import Message
from models.profile import UserProfile
from .graph_store import get_graph_store
from .knowledge import retrieve_strategy_card
from .llm_client import LLMClient, LLMConfigError, LLMError, StreamEvent
from .memory import build_memory_query, retrieve_relevant_memories, safe_embed_text
from .memory_extractor import should_extract_turn
from .prompt_builder import build_chat_messages
from .router import RouteDecision, route_turn
from .safety import CRISIS_FALLBACK_TEXT, CRISIS_UI_CARD
from .stream_parser import StreamCardParser
from .tools import ToolContext, default_tool_registry, get_active_tool_schemas
from .tracing import trace_span

MAX_TOOL_STEPS = 2
MAX_TOOL_CALLS_PER_STEP = 2


def sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _derive_conversation_title(user_text: str) -> str:
    compact = " ".join((user_text or "").strip().split())
    if not compact:
        return "新的对话"
    return compact[:18] + ("…" if len(compact) > 18 else "")


def _enqueue_post_turn_memory_task(
    *,
    conversation: Conversation,
    user_msg: Message,
    assistant_msg: Message,
    decision: RouteDecision,
    history_len: int,
    max_history: int,
) -> None:
    """Dispatch background memory extraction & rolling summary without ever blocking SSE."""
    if not current_app.config.get("MEMORY_EXTRACTION_ENABLED", False):
        return
    if decision.risk_level == "crisis" or decision.mode == "crisis_care":
        return
    if assistant_msg.status != "completed":
        return

    run_extraction = should_extract_turn(decision, user_msg.content)
    run_summary = history_len >= max_history
    if not run_extraction and not run_summary:
        return

    try:
        from tasks.memory_tasks import extract_turn_memories

        extract_turn_memories.delay(
            str(conversation.id),
            str(conversation.user_id),
            str(user_msg.id),
            str(assistant_msg.id),
            run_extraction=run_extraction,
            run_summary=run_summary,
        )
    except Exception as exc:
        current_app.logger.warning("Failed to enqueue background memory task: %s", exc)


def _load_recent_history(
    conversation_id: uuid.UUID,
    exclude_ids: set[uuid.UUID],
    max_messages: int,
) -> list[dict]:
    rows = (
        Message.query.filter_by(conversation_id=conversation_id)
        .filter(Message.status == "completed")
        .order_by(Message.created_at.desc())
        .limit(max_messages + len(exclude_ids) + 2)
        .all()
    )
    filtered = [m for m in reversed(rows) if m.id not in exclude_ids]
    return [{"role": m.role, "content": m.content} for m in filtered[-max_messages:]]


def _replay_completed_assistant(assistant_msg: Message) -> Iterator[str]:
    yield sse_event(
        "meta",
        {
            "message_id": str(assistant_msg.id),
            "mode": assistant_msg.mode or "empathy",
            "mood_tag": assistant_msg.mood_tag or "warm",
            "risk_level": assistant_msg.risk_level or "none",
            "user_emotion": assistant_msg.user_emotion or "",
            "replayed": True,
        },
    )
    if assistant_msg.content:
        yield sse_event("delta", {"text": assistant_msg.content})
    if assistant_msg.ui_payload:
        yield sse_event("ui_card", assistant_msg.ui_payload)
    yield sse_event(
        "done",
        {
            "message_id": str(assistant_msg.id),
            "status": assistant_msg.status,
            "replayed": True,
        },
    )


def _generate_and_persist_reply(
    *,
    conversation: Conversation,
    profile: Optional[UserProfile],
    user_msg: Message,
    assistant_msg: Message,
    llm_client: LLMClient,
    max_history: int,
    max_drain_seconds: float = 12.0,
) -> Iterator[str]:
    with trace_span(
        "youning.chat_turn",
        run_type="chain",
        inputs={
            "conversation_id": str(conversation.id),
            "user_message": user_msg.content,
        },
        metadata={
            "user_id": str(conversation.user_id),
            "persona_slug": conversation.persona.slug if conversation.persona else "youning",
        },
    ) as turn_run:
        history = _load_recent_history(
            conversation.id,
            exclude_ids={user_msg.id, assistant_msg.id},
            max_messages=max_history,
        )

        decision: RouteDecision = route_turn(user_msg.content, history, llm_client)

        assistant_msg.mode = decision.mode
        assistant_msg.mood_tag = decision.mood_tag
        assistant_msg.user_emotion = decision.user_emotion
        assistant_msg.risk_level = decision.risk_level
        user_msg.user_emotion = decision.user_emotion
        user_msg.risk_level = decision.risk_level
        db.session.commit()

        turn_run.metadata["mode"] = decision.mode
        turn_run.metadata["risk_level"] = decision.risk_level
        turn_run.metadata["need_memory"] = decision.need_memory
        turn_run.metadata["suggested_card_type"] = decision.suggested_card_type

        yield sse_event("meta", decision.to_meta(str(assistant_msg.id)))

        need_query_vec = (
            decision.risk_level != "crisis"
            and (decision.need_memory or decision.mode in ("unpack", "decide"))
        )
        query_vec = None
        if need_query_vec:
            query_text = build_memory_query(user_msg.content, history)
            query_vec = safe_embed_text(llm_client, query_text)

        memories: list[dict] = []
        graph_relations: list[dict] = []
        if decision.need_memory and decision.risk_level != "crisis":
            memories = retrieve_relevant_memories(
                conversation.user_id,
                query_embedding=query_vec,
                limit=5,
            )
            seed_limit = max(1, int(current_app.config.get("MEMORY_GRAPH_SEED_LIMIT", 3)))
            graph_relations = get_graph_store().retrieve_graph_context(
                user_id=conversation.user_id,
                query_text=user_msg.content,
                seed_memory_ids=[m["id"] for m in memories[:seed_limit] if m.get("id")],
                limit=6,
            )

        strategy_card: Optional[dict] = None
        if decision.risk_level != "crisis" and decision.mode in ("unpack", "decide"):
            strategy_card = retrieve_strategy_card(decision.mode, query_vec)
            if strategy_card:
                turn_run.metadata["strategy_card"] = strategy_card.get("title", "")

        persona_prompt = (
            conversation.persona.system_prompt
            if conversation.persona
            else "你是 Youning（柚宁），带着夏天的清凉与晚霞的宁静，温暖治愈、有活力且有思想深度的女性成长伙伴。"
        )
        prompt_messages = build_chat_messages(
            persona_system_prompt=persona_prompt,
            decision=decision,
            profile=profile.to_dict() if profile else None,
            running_summary=conversation.running_summary or "",
            memories=memories,
            graph_relations=graph_relations,
            history=history,
            user_text=user_msg.content,
            max_history=max_history,
            strategy_card=strategy_card,
        )

        parser = StreamCardParser()
        stream_iter: Optional[Iterator] = None
        finished_normally = False

        active_tools = (
            []
            if decision.risk_level == "crisis"
            else get_active_tool_schemas(decision.mode, current_app.config)
        )

        try:
            if active_tools and hasattr(llm_client, "chat_stream_events"):
                working_messages = list(prompt_messages)
                tool_ctx = ToolContext(
                    user_id=conversation.user_id,
                    conversation_id=conversation.id,
                    mode=decision.mode,
                )
                for step in range(MAX_TOOL_STEPS + 1):
                    step_tools = active_tools if step < MAX_TOOL_STEPS else None
                    pending_calls = ()
                    step_text_parts: list[str] = []
                    stream_iter = llm_client.chat_stream_events(working_messages, tools=step_tools)
                    for event in stream_iter:
                        if event.kind == "text" and event.text:
                            step_text_parts.append(event.text)
                            prose_delta = parser.feed(event.text)
                            if prose_delta:
                                yield sse_event("delta", {"text": prose_delta})
                        elif event.kind == "tool_calls" and event.tool_calls:
                            pending_calls = event.tool_calls

                    if pending_calls and step < MAX_TOOL_STEPS:
                        bounded_calls = pending_calls[:MAX_TOOL_CALLS_PER_STEP]
                        yield sse_event("status", {"text": "柚宁正在帮你查一下最新资料…"})
                        working_messages.append(
                            {
                                "role": "assistant",
                                "content": "".join(step_text_parts) or None,
                                "tool_calls": [
                                    {
                                        "id": tc.id,
                                        "type": "function",
                                        "function": {
                                            "name": tc.name,
                                            "arguments": tc.arguments,
                                        },
                                    }
                                    for tc in bounded_calls
                                ],
                            }
                        )
                        for tc in bounded_calls:
                            tool_result = default_tool_registry.execute(
                                tc.name,
                                tc.arguments,
                                ctx=tool_ctx,
                                mode=decision.mode,
                            )
                            working_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "content": tool_result,
                                }
                            )
                        continue
                    break
            else:
                stream_iter = llm_client.chat_stream(prompt_messages)
                for chunk in stream_iter:
                    prose_delta = parser.feed(chunk)
                    if prose_delta:
                        yield sse_event("delta", {"text": prose_delta})

            trailing, parsed_card = parser.finalize()
            if trailing:
                yield sse_event("delta", {"text": trailing})

            final_text = parser.full_prose
            final_card = CRISIS_UI_CARD if decision.risk_level == "crisis" else parsed_card

            if not final_text:
                if decision.risk_level == "crisis":
                    final_text = CRISIS_FALLBACK_TEXT
                    yield sse_event("delta", {"text": final_text})
                else:
                    assistant_msg.status = "interrupted"
                    db.session.commit()
                    finished_normally = True
                    turn_run.end(outputs={"status": "interrupted", "code": "EMPTY_RESPONSE"})
                    yield sse_event(
                        "error",
                        {
                            "message_id": str(assistant_msg.id),
                            "code": "EMPTY_RESPONSE",
                            "message": "刚才信号好像走神了一下，你可以点“重说一遍”。",
                        },
                    )
                    return

            assistant_msg.content = final_text
            assistant_msg.ui_payload = final_card
            assistant_msg.status = "completed"
            conversation.last_message_at = utcnow()
            db.session.commit()
            finished_normally = True

            _enqueue_post_turn_memory_task(
                conversation=conversation,
                user_msg=user_msg,
                assistant_msg=assistant_msg,
                decision=decision,
                history_len=len(history),
                max_history=max_history,
            )

            turn_run.end(
                outputs={
                    "reply": final_text,
                    "status": "completed",
                    "mode": decision.mode,
                    "risk_level": decision.risk_level,
                    "has_ui_card": final_card is not None,
                }
            )

            if final_card:
                yield sse_event("ui_card", final_card)

            yield sse_event(
                "done",
                {
                    "message_id": str(assistant_msg.id),
                    "conversation_id": str(conversation.id),
                    "conversation_title": conversation.title,
                    "status": "completed",
                    "mode": decision.mode,
                    "mood_tag": decision.mood_tag,
                    "risk_level": decision.risk_level,
                },
            )

        except GeneratorExit:
            if finished_normally:
                raise
            # Client disconnected mid-stream: drain remaining short reply so refresh shows complete message.
            deadline = time.monotonic() + max_drain_seconds
            completed = False
            if stream_iter is not None:
                try:
                    for item in stream_iter:
                        if isinstance(item, StreamEvent):
                            if item.kind == "text" and item.text:
                                parser.feed(item.text)
                        elif isinstance(item, str):
                            parser.feed(item)
                        if time.monotonic() > deadline:
                            break
                    else:
                        completed = True
                    parser.finalize()
                except Exception:
                    completed = False

            final_text = parser.full_prose
            final_card = CRISIS_UI_CARD if decision.risk_level == "crisis" else parser.ui_card
            if decision.risk_level == "crisis" and not final_text:
                final_text = CRISIS_FALLBACK_TEXT
                completed = True

            assistant_msg.content = final_text
            assistant_msg.ui_payload = final_card
            assistant_msg.status = "completed" if (completed and final_text) else "interrupted"
            conversation.last_message_at = utcnow()
            try:
                db.session.commit()
                if assistant_msg.status == "completed":
                    _enqueue_post_turn_memory_task(
                        conversation=conversation,
                        user_msg=user_msg,
                        assistant_msg=assistant_msg,
                        decision=decision,
                        history_len=len(history),
                        max_history=max_history,
                    )
            except Exception:
                db.session.rollback()
            turn_run.end(
                outputs={
                    "reply": final_text,
                    "status": assistant_msg.status,
                    "disconnected": True,
                }
            )
            raise

        except LLMConfigError as exc:
            if decision.risk_level == "crisis":
                assistant_msg.content = CRISIS_FALLBACK_TEXT
                assistant_msg.ui_payload = CRISIS_UI_CARD
                assistant_msg.status = "completed"
                conversation.last_message_at = utcnow()
                db.session.commit()
                turn_run.end(outputs={"reply": CRISIS_FALLBACK_TEXT, "status": "completed", "fallback": True})
                yield sse_event("delta", {"text": CRISIS_FALLBACK_TEXT})
                yield sse_event("ui_card", CRISIS_UI_CARD)
                yield sse_event(
                    "done",
                    {
                        "message_id": str(assistant_msg.id),
                        "status": "completed",
                        "risk_level": "crisis",
                    },
                )
                return

            assistant_msg.content = parser.full_prose
            assistant_msg.status = "interrupted"
            db.session.commit()
            turn_run.end(outputs={"status": "interrupted", "code": "LLM_NOT_CONFIGURED"})
            yield sse_event(
                "error",
                {
                    "message_id": str(assistant_msg.id),
                    "code": "LLM_NOT_CONFIGURED",
                    "message": str(exc),
                },
            )

        except LLMError as exc:
            current_app.logger.warning("LLM stream error: %s", exc)
            if decision.risk_level == "crisis":
                fallback = parser.full_prose or CRISIS_FALLBACK_TEXT
                assistant_msg.content = fallback
                assistant_msg.ui_payload = CRISIS_UI_CARD
                assistant_msg.status = "completed"
                conversation.last_message_at = utcnow()
                db.session.commit()
                turn_run.end(outputs={"reply": fallback, "status": "completed", "fallback": True})
                if not parser.full_prose:
                    yield sse_event("delta", {"text": fallback})
                yield sse_event("ui_card", CRISIS_UI_CARD)
                yield sse_event(
                    "done",
                    {
                        "message_id": str(assistant_msg.id),
                        "status": "completed",
                        "risk_level": "crisis",
                    },
                )
                return

            assistant_msg.content = parser.full_prose
            assistant_msg.status = "interrupted"
            conversation.last_message_at = utcnow()
            db.session.commit()
            turn_run.end(outputs={"status": "interrupted", "code": "UPSTREAM_STREAM_ERROR"})
            yield sse_event(
                "error",
                {
                    "message_id": str(assistant_msg.id),
                    "code": "UPSTREAM_STREAM_ERROR",
                    "message": "网络稍微卡了一下，刚刚说到一半的内容已经帮你留着了，可以点“重说一遍”。",
                },
            )


def stream_chat_turn(
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    content: str,
    client_msg_id: Optional[str],
    llm_client: LLMClient,
    max_history: int = 14,
) -> Iterator[str]:
    """Entry point for POST /conversations/:id/messages with client_msg_id idempotency."""
    conversation = Conversation.query.filter_by(id=conversation_id, user_id=user_id).first()
    if conversation is None:
        yield sse_event("error", {"code": "NOT_FOUND", "message": "对话不存在。"})
        return

    clean_text = (content or "").strip()
    clean_client_id = (client_msg_id or "").strip()[:64] or None
    profile = db.session.get(UserProfile, user_id)

    user_msg: Optional[Message] = None
    assistant_msg: Optional[Message] = None

    if clean_client_id:
        existing_user = Message.query.filter_by(
            user_id=user_id,
            client_msg_id=clean_client_id,
            role="user",
        ).first()
        if existing_user is not None:
            if existing_user.conversation_id != conversation.id:
                yield sse_event(
                    "error",
                    {
                        "code": "CLIENT_MSG_ID_CONFLICT",
                        "message": "消息标识与当前会话不匹配，请刷新后重试。",
                    },
                )
                return
            user_msg = existing_user
            existing_reply = (
                Message.query.filter_by(
                    conversation_id=conversation.id,
                    reply_to_message_id=existing_user.id,
                    role="assistant",
                )
                .order_by(Message.created_at.desc())
                .first()
            )
            if existing_reply is not None:
                if existing_reply.status == "completed":
                    yield from _replay_completed_assistant(existing_reply)
                    return
                if existing_reply.status == "streaming":
                    yield sse_event(
                        "error",
                        {
                            "message_id": str(existing_reply.id),
                            "code": "ALREADY_STREAMING",
                            "message": "上一条消息还在回复中，稍等几秒刷新即可看到完整内容。",
                        },
                    )
                    return
                # Reuse interrupted placeholder
                assistant_msg = existing_reply
                assistant_msg.content = ""
                assistant_msg.ui_payload = None
                assistant_msg.status = "streaming"

    if user_msg is None:
        user_msg = Message(
            conversation_id=conversation.id,
            user_id=user_id,
            client_msg_id=clean_client_id,
            role="user",
            content=clean_text,
            status="completed",
        )
        db.session.add(user_msg)
        db.session.flush()

        if conversation.title == "新的对话":
            conversation.title = _derive_conversation_title(clean_text)

    if assistant_msg is None:
        assistant_msg = Message(
            conversation_id=conversation.id,
            user_id=user_id,
            reply_to_message_id=user_msg.id,
            role="assistant",
            content="",
            status="streaming",
        )
        db.session.add(assistant_msg)

    conversation.last_message_at = utcnow()
    db.session.commit()

    yield from _generate_and_persist_reply(
        conversation=conversation,
        profile=profile,
        user_msg=user_msg,
        assistant_msg=assistant_msg,
        llm_client=llm_client,
        max_history=max_history,
    )


def regenerate_assistant_message(
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    assistant_msg_id: uuid.UUID,
    llm_client: LLMClient,
    max_history: int = 14,
) -> Iterator[str]:
    """Retry an interrupted or completed assistant reply cleanly in place."""
    conversation = Conversation.query.filter_by(id=conversation_id, user_id=user_id).first()
    if conversation is None:
        yield sse_event("error", {"code": "NOT_FOUND", "message": "对话不存在。"})
        return

    assistant_msg = Message.query.filter_by(
        id=assistant_msg_id,
        conversation_id=conversation.id,
        user_id=user_id,
        role="assistant",
    ).first()
    if assistant_msg is None:
        yield sse_event("error", {"code": "NOT_FOUND", "message": "未找到该条回复。"})
        return

    if assistant_msg.reply_to_message_id:
        user_msg = db.session.get(Message, assistant_msg.reply_to_message_id)
    else:
        user_msg = (
            Message.query.filter_by(conversation_id=conversation.id, role="user")
            .filter(Message.created_at <= assistant_msg.created_at)
            .order_by(Message.created_at.desc())
            .first()
        )
    if user_msg is None:
        yield sse_event(
            "error",
            {"code": "SOURCE_MESSAGE_NOT_FOUND", "message": "未找到对应的原始提问。"},
        )
        return

    profile = db.session.get(UserProfile, user_id)
    assistant_msg.content = ""
    assistant_msg.ui_payload = None
    assistant_msg.status = "streaming"
    db.session.commit()

    yield from _generate_and_persist_reply(
        conversation=conversation,
        profile=profile,
        user_msg=user_msg,
        assistant_msg=assistant_msg,
        llm_client=llm_client,
        max_history=max_history,
    )

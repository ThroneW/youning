"""Conversation CRUD, SSE streaming chat endpoint, and message regeneration."""
from flask import Blueprint, Response, current_app, g, request, stream_with_context
from agent.llm_client import LLMClient
from agent.orchestrator import regenerate_assistant_message, stream_chat_turn
from extensions.ext_database import db
from models.conversation import Conversation
from models.message import Message
from models.profile import UserProfile
from seed import seed_default_personas
from .common import fail, login_required, ok, parse_uuid


bp = Blueprint("conversations", __name__, url_prefix="/api/v1/conversations")


def _get_llm_client() -> LLMClient:
    factory = current_app.extensions.get("llm_client_factory")
    if callable(factory):
        return factory(current_app.config)
    return LLMClient.from_app_config(current_app.config)


def _get_owned_conversation(conv_id_raw: str):
    conv_id = parse_uuid(conv_id_raw)
    if conv_id is None:
        return None
    return Conversation.query.filter_by(id=conv_id, user_id=g.current_user.id).first()


@bp.route("", methods=["GET"])
@login_required
def list_conversations():
    convs = (
        Conversation.query.filter_by(user_id=g.current_user.id)
        .order_by(Conversation.last_message_at.desc(), Conversation.created_at.desc())
        .limit(100)
        .all()
    )
    return ok({"conversations": [c.to_dict() for c in convs]})


@bp.route("", methods=["POST"])
@login_required
def create_conversation():
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title") or "").strip()[:120] or "新的对话"

    profile = db.session.get(UserProfile, g.current_user.id)
    if profile is not None:
        persona_id = profile.persona_id
    else:
        persona_id = seed_default_personas().id

    conv = Conversation(
        user_id=g.current_user.id,
        persona_id=persona_id,
        title=title,
    )
    db.session.add(conv)
    db.session.commit()
    return ok({"conversation": conv.to_dict()}, 201)


@bp.route("/<conv_id>", methods=["PATCH"])
@login_required
def rename_conversation(conv_id: str):
    conv = _get_owned_conversation(conv_id)
    if conv is None:
        return fail("NOT_FOUND", "对话不存在。", 404)
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title") or "").strip()[:120]
    if not title:
        return fail("INVALID_TITLE", "标题不能为空。", 400)
    conv.title = title
    db.session.commit()
    return ok({"conversation": conv.to_dict()})


@bp.route("/<conv_id>", methods=["DELETE"])
@login_required
def delete_conversation(conv_id: str):
    conv = _get_owned_conversation(conv_id)
    if conv is None:
        return fail("NOT_FOUND", "对话不存在。", 404)
    db.session.delete(conv)
    db.session.commit()
    return ok({"deleted": True})


@bp.route("/<conv_id>/messages", methods=["GET"])
@login_required
def list_messages(conv_id: str):
    conv = _get_owned_conversation(conv_id)
    if conv is None:
        return fail("NOT_FOUND", "对话不存在。", 404)
    msgs = (
        Message.query.filter_by(conversation_id=conv.id, user_id=g.current_user.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return ok({"conversation": conv.to_dict(), "messages": [m.to_dict() for m in msgs]})


@bp.route("/<conv_id>/messages", methods=["POST"])
@login_required
def send_message(conv_id: str):
    conv = _get_owned_conversation(conv_id)
    if conv is None:
        return fail("NOT_FOUND", "对话不存在。", 404)

    payload = request.get_json(silent=True) or {}
    content = str(payload.get("content") or "").strip()
    client_msg_id = payload.get("client_msg_id")

    if not content:
        return fail("EMPTY_MESSAGE", "先写点什么再发吧。", 400)
    if len(content) > 4000:
        return fail("MESSAGE_TOO_LONG", "单条消息请控制在 4000 字以内。", 400)

    llm_client = _get_llm_client()
    max_history = int(current_app.config.get("SHORT_TERM_MAX_MESSAGES", 14))
    user_id = g.current_user.id
    conversation_id = conv.id

    def event_stream():
        yield from stream_chat_turn(
            conversation_id=conversation_id,
            user_id=user_id,
            content=content,
            client_msg_id=client_msg_id,
            llm_client=llm_client,
            max_history=max_history,
        )

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@bp.route("/<conv_id>/messages/<msg_id>/regenerate", methods=["POST"])
@login_required
def regenerate_message(conv_id: str, msg_id: str):
    conv = _get_owned_conversation(conv_id)
    if conv is None:
        return fail("NOT_FOUND", "对话不存在。", 404)
    parsed_msg_id = parse_uuid(msg_id)
    if parsed_msg_id is None:
        return fail("INVALID_MESSAGE_ID", "消息 ID 无效。", 400)

    assistant_msg = Message.query.filter_by(
        id=parsed_msg_id,
        conversation_id=conv.id,
        user_id=g.current_user.id,
        role="assistant",
    ).first()
    if assistant_msg is None:
        return fail("NOT_FOUND", "未找到该条回复。", 404)

    llm_client = _get_llm_client()
    max_history = int(current_app.config.get("SHORT_TERM_MAX_MESSAGES", 14))
    user_id = g.current_user.id
    conversation_id = conv.id
    assistant_msg_id = assistant_msg.id

    def event_stream():
        yield from regenerate_assistant_message(
            conversation_id=conversation_id,
            user_id=user_id,
            assistant_msg_id=assistant_msg_id,
            llm_client=llm_client,
            max_history=max_history,
        )

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

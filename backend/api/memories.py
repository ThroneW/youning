"""User-controlled memory notebook CRUD (strict user_id isolation, auto-embedding & atomic deletion)."""
from flask import Blueprint, current_app, g, request
from agent.llm_client import LLMClient
from agent.memory import safe_embed_text
from extensions.ext_database import db
from models.memory import MEMORY_TYPES, UserMemory
from .common import fail, login_required, ok, parse_uuid


bp = Blueprint("memories", __name__, url_prefix="/api/v1/memories")


def _get_llm_client() -> LLMClient:
    factory = current_app.extensions.get("llm_client_factory")
    if callable(factory):
        return factory(current_app.config)
    return LLMClient.from_app_config(current_app.config)


@bp.route("", methods=["GET"])
@login_required
def list_memories():
    q = str(request.args.get("q") or "").strip()
    mem_type = str(request.args.get("type") or "").strip()

    query = UserMemory.query.filter_by(user_id=g.current_user.id, is_deleted=False)
    if mem_type and mem_type in MEMORY_TYPES:
        query = query.filter_by(memory_type=mem_type)
    if q:
        query = query.filter(UserMemory.content.ilike(f"%{q}%"))

    rows = query.order_by(UserMemory.importance.desc(), UserMemory.updated_at.desc()).limit(100).all()
    return ok({"memories": [m.to_dict() for m in rows]})


@bp.route("", methods=["POST"])
@login_required
def create_memory():
    payload = request.get_json(silent=True) or {}
    content = str(payload.get("content") or "").strip()
    if not content or len(content) > 500:
        return fail("INVALID_CONTENT", "记忆内容需在 1 到 500 字之间。", 400)

    mem_type = str(payload.get("memory_type") or "fact").strip()
    if mem_type not in MEMORY_TYPES:
        return fail("INVALID_MEMORY_TYPE", "不支持的记忆分类。", 400)

    emotion_tag = str(payload.get("emotion_tag") or "").strip()[:64]
    try:
        importance = float(payload.get("importance", 0.7))
    except (ValueError, TypeError):
        importance = 0.7
    importance = max(0.1, min(1.0, importance))

    embedding = safe_embed_text(_get_llm_client(), content)
    memory = UserMemory(
        user_id=g.current_user.id,
        memory_type=mem_type,
        content=content,
        emotion_tag=emotion_tag,
        importance=importance,
        embedding=embedding,
    )
    db.session.add(memory)
    db.session.commit()
    return ok({"memory": memory.to_dict()}, 201)


@bp.route("/<mem_id>", methods=["PATCH"])
@login_required
def update_memory(mem_id: str):
    parsed_id = parse_uuid(mem_id)
    if parsed_id is None:
        return fail("NOT_FOUND", "记忆不存在。", 404)
    memory = UserMemory.query.filter_by(
        id=parsed_id, user_id=g.current_user.id, is_deleted=False
    ).first()
    if memory is None:
        return fail("NOT_FOUND", "记忆不存在。", 404)

    payload = request.get_json(silent=True) or {}
    if "content" in payload:
        content = str(payload.get("content") or "").strip()
        if not content or len(content) > 500:
            return fail("INVALID_CONTENT", "记忆内容需在 1 到 500 字之间。", 400)
        memory.content = content
        memory.embedding = safe_embed_text(_get_llm_client(), content)
    if "memory_type" in payload:
        mem_type = str(payload.get("memory_type") or "").strip()
        if mem_type not in MEMORY_TYPES:
            return fail("INVALID_MEMORY_TYPE", "不支持的记忆分类。", 400)
        memory.memory_type = mem_type
    if "emotion_tag" in payload:
        memory.emotion_tag = str(payload.get("emotion_tag") or "").strip()[:64]
    if "importance" in payload:
        try:
            imp = float(payload.get("importance"))
            memory.importance = max(0.1, min(1.0, imp))
        except (ValueError, TypeError):
            pass

    db.session.commit()
    return ok({"memory": memory.to_dict()})


@bp.route("/<mem_id>", methods=["DELETE"])
@login_required
def delete_memory(mem_id: str):
    parsed_id = parse_uuid(mem_id)
    if parsed_id is None:
        return fail("NOT_FOUND", "记忆不存在。", 404)
    memory = UserMemory.query.filter_by(
        id=parsed_id, user_id=g.current_user.id, is_deleted=False
    ).first()
    if memory is None:
        return fail("NOT_FOUND", "记忆不存在。", 404)

    # Atomic in PostgreSQL: soft-delete & wipe vector in one transaction.
    memory.is_deleted = True
    memory.embedding = None
    db.session.commit()
    return ok({"deleted": True})

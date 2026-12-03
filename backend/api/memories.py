"""User-controlled memory notebook CRUD & personal graph API (strict user_id isolation & atomic deletion)."""
from flask import Blueprint, current_app, g, request
from agent.graph_store import get_graph_store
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


def _enqueue_graph_sync(user_id, memory_id, *, replace_existing: bool = False) -> None:
    if not current_app.config.get("MEMORY_EXTRACTION_ENABLED", False):
        return
    if not get_graph_store().enabled:
        return
    try:
        from tasks.memory_tasks import sync_memory_graph

        sync_memory_graph.delay(
            str(user_id),
            str(memory_id),
            replace_existing=replace_existing,
        )
    except Exception as exc:
        current_app.logger.warning("Failed to enqueue sync_memory_graph: %s", exc)


@bp.route("/graph", methods=["GET"])
@login_required
def get_memory_graph():
    graph = get_graph_store().get_user_graph(g.current_user.id)
    return ok({"graph": graph})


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
    _enqueue_graph_sync(g.current_user.id, memory.id, replace_existing=False)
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
    content_changed = False
    if "content" in payload:
        content = str(payload.get("content") or "").strip()
        if not content or len(content) > 500:
            return fail("INVALID_CONTENT", "记忆内容需在 1 到 500 字之间。", 400)
        memory.content = content
        memory.embedding = safe_embed_text(_get_llm_client(), content)
        content_changed = True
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
    if content_changed:
        _enqueue_graph_sync(g.current_user.id, memory.id, replace_existing=True)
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
    # Immediately cascade-prune provenance in Neo4j (graceful no-op if disabled).
    get_graph_store().remove_memory_provenance(user_id=g.current_user.id, memory_id=memory.id)
    return ok({"deleted": True})

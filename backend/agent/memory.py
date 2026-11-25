"""Memory embedding, pgvector hybrid retrieval, and similarity lookup services."""
from datetime import datetime, timezone
import logging
import math
from typing import Optional
import uuid
from models.memory import UserMemory
from .llm_client import LLMClient, LLMConfigError, LLMError
from .tracing import trace_span

logger = logging.getLogger(__name__)


def _time_decay_score(happened_at: Optional[datetime], half_life_days: float = 45.0) -> float:
    if happened_at is None:
        return 0.5
    now = datetime.now(timezone.utc)
    if happened_at.tzinfo is None:
        happened_at = happened_at.replace(tzinfo=timezone.utc)
    delta_days = max(0.0, (now - happened_at).total_seconds() / 86400.0)
    lam = math.log(2.0) / max(1.0, half_life_days)
    return math.exp(-lam * delta_days)


def build_memory_query(user_text: str, history: Optional[list[dict]] = None) -> str:
    """Enrich very short follow-up turns (<12 chars) with the previous user utterance for better recall."""
    clean = (user_text or "").strip()
    if not clean or len(clean) >= 12 or not history:
        return clean
    for item in reversed(history):
        if item.get("role") == "user":
            prev = (item.get("content") or "").strip()
            if prev:
                return f"前情：{prev[:80]}\n当前：{clean}"
    return clean


def safe_embed_text(llm_client: Optional[LLMClient], text: str) -> Optional[list[float]]:
    """Compute a 1024-d embedding vector, degrading gracefully to None on missing key or upstream error."""
    clean = (text or "").strip()
    if not clean or llm_client is None or not hasattr(llm_client, "embed"):
        return None

    with trace_span(
        "youning.embed",
        run_type="embedding",
        inputs={"text_preview": clean[:120], "length": len(clean)},
    ) as run:
        try:
            vec = llm_client.embed(clean)
            if not vec or not isinstance(vec, list):
                run.end(outputs={"ok": False, "reason": "empty_vector"})
                return None
            run.end(outputs={"ok": True, "dim": len(vec)})
            return vec
        except (LLMConfigError, LLMError) as exc:
            logger.warning("Embedding unavailable, degrading gracefully: %s", exc)
            run.end(outputs={"ok": False, "error": str(exc)})
            return None
        except Exception as exc:  # pragma: no cover - defensive fallback
            logger.warning("Unexpected embedding failure, degrading gracefully: %s", exc)
            run.end(outputs={"ok": False, "error": str(exc)})
            return None


def retrieve_relevant_memories(
    user_id: uuid.UUID,
    query_embedding: Optional[list[float]] = None,
    limit: int = 5,
    min_similarity: float = 0.32,
) -> list[dict]:
    """Retrieve top relevant memories for a user with strict semantic purity.

    - When `query_embedding` is provided AND the user already has embedded memories:
      runs PostgreSQL + pgvector cosine search and re-ranks with
      `0.65 * similarity + 0.20 * importance + 0.15 * time_decay`.
      Returns `[]` if nothing passes `min_similarity` (never pollutes prompt with unrelated notes).
    - When `query_embedding` is None (unconfigured/degraded) OR user has zero embedded memories yet:
      falls back gracefully to importance + recency ranking.
    """
    with trace_span(
        "youning.retrieve_memories",
        run_type="retriever",
        inputs={
            "user_id": str(user_id),
            "has_query_embedding": query_embedding is not None,
            "limit": limit,
            "min_similarity": min_similarity,
        },
    ) as run:
        base_query = UserMemory.query.filter_by(user_id=user_id, is_deleted=False)

        if query_embedding is not None:
            has_embedded = (
                base_query.filter(UserMemory.embedding.isnot(None)).with_entities(UserMemory.id).first()
                is not None
            )
            if has_embedded:
                distance_expr = UserMemory.embedding.cosine_distance(query_embedding)
                rows = (
                    base_query.filter(UserMemory.embedding.isnot(None))
                    .add_columns((1.0 - distance_expr).label("similarity"))
                    .order_by(distance_expr.asc())
                    .limit(max(15, limit * 3))
                    .all()
                )
                scored = []
                top_raw_sim = 0.0
                for memory, sim in rows:
                    similarity = float(sim or 0.0)
                    top_raw_sim = max(top_raw_sim, similarity)
                    if similarity < min_similarity:
                        continue
                    decay = _time_decay_score(memory.happened_at)
                    score = 0.65 * similarity + 0.20 * float(memory.importance) + 0.15 * decay
                    scored.append((score, similarity, memory))
                scored.sort(key=lambda item: item[0], reverse=True)
                results = [m.to_dict() for _, _, m in scored[:limit]]
                run.end(
                    outputs={
                        "count": len(results),
                        "strategy": "pgvector_hybrid",
                        "top_similarity": round(top_raw_sim, 4),
                    }
                )
                return results

        fallback_rows = (
            base_query.order_by(UserMemory.importance.desc(), UserMemory.updated_at.desc())
            .limit(limit)
            .all()
        )
        results = [m.to_dict() for m in fallback_rows]
        run.end(outputs={"count": len(results), "strategy": "manual_fallback"})
        return results


def find_similar_memories(
    user_id: uuid.UUID,
    query_embedding: Optional[list[float]] = None,
    limit: int = 3,
    min_similarity: float = 0.40,
) -> list[tuple[UserMemory, float]]:
    """Find Top-K existing non-deleted memories of the same user for ADD/UPDATE/SKIP deduplication."""
    base_query = UserMemory.query.filter_by(user_id=user_id, is_deleted=False)

    if query_embedding is not None:
        has_embedded = (
            base_query.filter(UserMemory.embedding.isnot(None)).with_entities(UserMemory.id).first()
            is not None
        )
        if has_embedded:
            distance_expr = UserMemory.embedding.cosine_distance(query_embedding)
            rows = (
                base_query.filter(UserMemory.embedding.isnot(None))
                .add_columns((1.0 - distance_expr).label("similarity"))
                .order_by(distance_expr.asc())
                .limit(limit)
                .all()
            )
            return [
                (memory, float(sim or 0.0))
                for memory, sim in rows
                if float(sim or 0.0) >= min_similarity
            ]

    # Degraded fallback when embedding is unavailable: return recent memories for text-level dedup.
    recent_rows = (
        base_query.order_by(UserMemory.updated_at.desc())
        .limit(max(limit, 5))
        .all()
    )
    return [(memory, 0.0) for memory in recent_rows]

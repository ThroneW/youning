"""Memory retrieval service (pgvector hybrid search ready + Milestone 1 manual notes)."""
from datetime import datetime, timezone
import math
from typing import Optional
import uuid
from models.memory import UserMemory
from .tracing import trace_span


def _time_decay_score(happened_at: Optional[datetime], half_life_days: float = 45.0) -> float:
    if happened_at is None:
        return 0.5
    now = datetime.now(timezone.utc)
    if happened_at.tzinfo is None:
        happened_at = happened_at.replace(tzinfo=timezone.utc)
    delta_days = max(0.0, (now - happened_at).total_seconds() / 86400.0)
    lam = math.log(2.0) / max(1.0, half_life_days)
    return math.exp(-lam * delta_days)


def retrieve_relevant_memories(
    user_id: uuid.UUID,
    query_embedding: Optional[list[float]] = None,
    limit: int = 5,
    min_similarity: float = 0.32,
) -> list[dict]:
    """Retrieve top memories for a user.

    - When `query_embedding` is provided and embedded memories exist (Milestone 2+),
      runs PostgreSQL + pgvector cosine search and re-ranks with similarity + importance + time decay.
    - Otherwise (Milestone 1 manual notebook entries without embeddings),
      returns the most important/recent non-deleted entries for gentle personalization.
    """
    with trace_span(
        "youning.retrieve_memories",
        run_type="retriever",
        inputs={
            "user_id": str(user_id),
            "has_query_embedding": query_embedding is not None,
            "limit": limit,
        },
    ) as run:
        base_query = UserMemory.query.filter_by(user_id=user_id, is_deleted=False)

        if query_embedding is not None:
            distance_expr = UserMemory.embedding.cosine_distance(query_embedding)
            rows = (
                base_query.filter(UserMemory.embedding.isnot(None))
                .add_columns((1.0 - distance_expr).label("similarity"))
                .order_by(distance_expr.asc())
                .limit(max(15, limit * 3))
                .all()
            )
            scored = []
            for memory, sim in rows:
                similarity = float(sim or 0.0)
                if similarity < min_similarity:
                    continue
                decay = _time_decay_score(memory.happened_at)
                score = 0.65 * similarity + 0.20 * float(memory.importance) + 0.15 * decay
                scored.append((score, memory))
            scored.sort(key=lambda item: item[0], reverse=True)
            if scored:
                results = [m.to_dict() for _, m in scored[:limit]]
                run.end(outputs={"count": len(results), "strategy": "pgvector_hybrid"})
                return results

        # Fallback: Milestone 1 manual memories (importance + recency)
        fallback_rows = (
            base_query.order_by(UserMemory.importance.desc(), UserMemory.updated_at.desc())
            .limit(limit)
            .all()
        )
        results = [m.to_dict() for m in fallback_rows]
        run.end(outputs={"count": len(results), "strategy": "manual_fallback"})
        return results

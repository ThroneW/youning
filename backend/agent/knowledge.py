"""Progressive methodology strategy card retrieval (only for unpack & decide modes)."""
from typing import Optional
from models.knowledge import KnowledgeCard
from .tracing import trace_span

ALLOWED_STRATEGY_MODES = ("unpack", "decide")


def retrieve_strategy_card(
    mode: str,
    query_embedding: Optional[list[float]],
    *,
    min_similarity: float = 0.35,
) -> Optional[dict]:
    """Retrieve Top-1 matching methodology strategy card for unpack/decide turns.

    - Strictly returns None for empathy, daily, crisis_care, or when query_embedding is unavailable.
    - Buckets by category prefix (`unpack_%` / `decide_%`) to prevent cross-mode mismatch.
    """
    if mode not in ALLOWED_STRATEGY_MODES or query_embedding is None:
        return None

    with trace_span(
        "youning.retrieve_knowledge",
        run_type="retriever",
        inputs={"mode": mode, "min_similarity": min_similarity},
    ) as run:
        distance_expr = KnowledgeCard.embedding.cosine_distance(query_embedding)
        row = (
            KnowledgeCard.query.filter(
                KnowledgeCard.is_active.is_(True),
                KnowledgeCard.embedding.isnot(None),
                KnowledgeCard.category.like(f"{mode}_%"),
            )
            .add_columns((1.0 - distance_expr).label("similarity"))
            .order_by(distance_expr.asc())
            .limit(1)
            .first()
        )
        if row is None:
            run.end(outputs={"matched_title": None, "similarity": 0.0})
            return None

        card, sim = row
        similarity = float(sim or 0.0)
        if similarity < min_similarity:
            run.end(
                outputs={
                    "matched_title": None,
                    "top_candidate": card.title,
                    "similarity": round(similarity, 4),
                }
            )
            return None

        result = card.to_dict()
        result["similarity"] = round(similarity, 4)
        run.end(
            outputs={
                "matched_title": card.title,
                "category": card.category,
                "similarity": round(similarity, 4),
            }
        )
        return result

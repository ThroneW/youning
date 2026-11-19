"""Celery background tasks skeleton (expanded in Milestone 2 for async memory extraction)."""
from celery import shared_task


@shared_task(name="youning.extract_turn_memories")
def extract_turn_memories(conversation_id: str, user_id: str, message_id: str) -> dict:
    """Placeholder hooked into Milestone 2 async memory extraction pipeline."""
    return {
        "status": "deferred_to_milestone_2",
        "conversation_id": conversation_id,
        "user_id": user_id,
        "message_id": message_id,
    }

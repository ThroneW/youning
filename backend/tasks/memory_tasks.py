"""Celery background tasks for post-turn memory extraction, dedup, profile enrichment & rolling summary."""
import logging
import uuid
from celery import shared_task
from flask import current_app
from agent.llm_client import LLMClient
from agent.memory_extractor import run_post_turn_memory_pipeline
from extensions.ext_redis import redis_ext

logger = logging.getLogger(__name__)


def _resolve_llm_client() -> LLMClient:
    factory = current_app.extensions.get("llm_client_factory")
    if callable(factory):
        return factory(current_app.config)
    return LLMClient.from_app_config(current_app.config)


@shared_task(name="youning.extract_turn_memories", ignore_result=True, max_retries=1)
def extract_turn_memories(
    conversation_id: str,
    user_id: str,
    user_message_id: str,
    assistant_message_id: str,
    run_extraction: bool = True,
    run_summary: bool = True,
) -> dict:
    """Async Celery entrypoint for Milestone 2 memory & rolling summary pipeline."""
    try:
        conv_uuid = uuid.UUID(str(conversation_id))
        user_uuid = uuid.UUID(str(user_id))
        user_msg_uuid = uuid.UUID(str(user_message_id))
        assistant_msg_uuid = uuid.UUID(str(assistant_message_id))
    except (ValueError, TypeError) as exc:
        logger.warning("Invalid UUID passed to extract_turn_memories: %s", exc)
        return {"status": "invalid_uuid"}

    llm_client = _resolve_llm_client()
    max_history = int(current_app.config.get("SHORT_TERM_MAX_MESSAGES", 14))
    summary_batch_size = int(current_app.config.get("SUMMARY_BATCH_MESSAGES", 4))

    return run_post_turn_memory_pipeline(
        conversation_id=conv_uuid,
        user_id=user_uuid,
        user_message_id=user_msg_uuid,
        assistant_message_id=assistant_msg_uuid,
        llm_client=llm_client,
        run_extraction=bool(run_extraction),
        run_summary=bool(run_summary),
        max_history=max_history,
        summary_batch_size=summary_batch_size,
        redis_client=redis_ext.client,
    )

"""Pytest fixtures using an isolated temporary schema in PostgreSQL + pgvector."""
import os
from pathlib import Path
import sys
import uuid
import pytest
from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["YOUNING_SKIP_DEFAULT_APP"] = "1"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from agent.llm_client import LLMError  # noqa: E402
from app import create_app  # noqa: E402
from config import EMBEDDING_DIM, build_database_uri  # noqa: E402
from extensions.ext_database import db  # noqa: E402
from seed import seed_default_personas  # noqa: E402


class FakeLLMClient:
    """Deterministic stub LLM for testing SSE, routing, UI cards, embeddings, and error recovery."""

    def __init__(self):
        self.router_response = {
            "risk_level": "none",
            "mode": "empathy",
            "user_emotion": "委屈",
            "mood_tag": "listening",
            "need_memory": True,
            "suggest_choice_card": False,
            "choice_card_intent": "",
        }
        self.stream_chunks = ["我在听呢，", "慢慢说就好。"]
        self.fail_after_chunks: int | None = None
        self.last_prompt_messages: list[dict] = []
        self.chat_calls = 0
        self.embed_calls: list[str] = []
        self.embed_fn = None

    def chat_json(self, messages, *, use_router_model=True, temperature=None):
        return dict(self.router_response)

    def chat_structured(self, messages, response_model, *, use_router_model=True, temperature=None):
        return response_model.model_validate(
            self.chat_json(messages, use_router_model=use_router_model, temperature=temperature)
        )

    def embed(self, text: str) -> list[float]:
        self.embed_calls.append(text)
        if callable(self.embed_fn):
            return self.embed_fn(text)
        # Default deterministic unit vector along axis 0 unless overridden
        vec = [0.0] * EMBEDDING_DIM
        vec[0] = 1.0
        return vec

    def chat_stream(self, messages, *, temperature=None, tools=None):
        self.chat_calls += 1
        self.last_prompt_messages = messages
        for idx, chunk in enumerate(self.stream_chunks):
            if self.fail_after_chunks is not None and idx >= self.fail_after_chunks:
                raise LLMError("Simulated upstream stream drop")
            yield chunk


@pytest.fixture()
def fake_llm():
    return FakeLLMClient()


@pytest.fixture()
def app(fake_llm):
    schema = f"youning_test_{uuid.uuid4().hex[:10]}"
    base_uri = build_database_uri()

    # Create the isolated schema BEFORE SQLAlchemy opens pooled connections with search_path.
    admin_engine = create_engine(base_uri)
    with admin_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))

    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": base_uri,
            "SQLALCHEMY_ENGINE_OPTIONS": {
                "pool_pre_ping": True,
                "execution_options": {"schema_translate_map": {None: schema}},
            },
        }
    )
    test_app.extensions["llm_client_factory"] = lambda _cfg: fake_llm

    with test_app.app_context():
        db.create_all()
        seed_default_personas()

    yield test_app

    with test_app.app_context():
        db.session.remove()
        db.engine.dispose()
    with admin_engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    admin_engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()

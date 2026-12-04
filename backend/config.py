"""Application configuration loaded from repository-root .env and process env."""
from datetime import timedelta
import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy.engine import URL


REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env", override=False, interpolate=False)


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def build_database_uri() -> str:
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        return explicit
    password = os.environ.get("DB_PASSWORD", "")
    if not password:
        raise RuntimeError(
            "Missing required environment variable: DB_PASSWORD. "
            "Copy .env.example to .env and configure DB_PASSWORD."
        )
    return URL.create(
        "postgresql+psycopg2",
        username=_env("DB_USERNAME", "youning"),
        password=password,
        host=_env("DB_HOST", "127.0.0.1"),
        port=_env_int("DB_PORT", 5435),
        database=_env("DB_DATABASE", "youning"),
    ).render_as_string(hide_password=False)


def build_redis_url() -> str:
    explicit = os.environ.get("REDIS_URL")
    if explicit:
        return explicit
    host = _env("REDIS_HOST", "127.0.0.1")
    port = _env_int("REDIS_PORT", 6385)
    db_index = _env_int("REDIS_DB", 0)
    return f"redis://{host}:{port}/{db_index}"


def load_app_config(testing: bool = False) -> dict:
    secret_key = os.environ.get("SECRET_KEY", "")
    if not secret_key:
        if testing:
            secret_key = "test-only-secret-key"
        else:
            raise RuntimeError(
                "Missing required environment variable: SECRET_KEY. "
                "Copy .env.example to .env and configure SECRET_KEY."
            )

    redis_url = build_redis_url()
    chat_base_url = _env("CHAT_MODEL_BASE_URL", "https://api.deepseek.com")
    chat_api_key = _env("CHAT_MODEL_API_KEY", "")
    chat_model_name = _env("CHAT_MODEL_NAME", "deepseek-chat")
    langsmith_api_key = _env("LANGSMITH_API_KEY", _env("LANGCHAIN_API_KEY", ""))
    langsmith_enabled = (
        False
        if testing
        else (
            (_env_bool("LANGSMITH_TRACING", False) or _env_bool("LANGCHAIN_TRACING_V2", False))
            and bool(langsmith_api_key)
            and not langsmith_api_key.startswith(("your-", "lsv2_your"))
        )
    )

    return {
        "DEBUG": _env_bool("DEBUG", False),
        "TESTING": testing,
        "TIMEZONE": _env("TIMEZONE", "Asia/Shanghai"),
        "SECRET_KEY": secret_key,
        "SQLALCHEMY_DATABASE_URI": (
            os.environ.get("TEST_DATABASE_URL", "")
            if testing and os.environ.get("TEST_DATABASE_URL")
            else build_database_uri()
        ),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(days=14),
        "REDIS_URL": redis_url,
        "CELERY": {
            "broker_url": redis_url,
            "result_backend": redis_url,
            "task_ignore_result": True,
            "timezone": _env("TIMEZONE", "Asia/Shanghai"),
        },
        # Decoupled model settings
        "CHAT_MODEL_BASE_URL": chat_base_url,
        "CHAT_MODEL_API_KEY": chat_api_key,
        "CHAT_MODEL_NAME": chat_model_name,
        "CHAT_TEMPERATURE": _env_float("CHAT_TEMPERATURE", 0.85),
        "ROUTER_MODEL_BASE_URL": _env("ROUTER_MODEL_BASE_URL", chat_base_url),
        "ROUTER_MODEL_API_KEY": _env("ROUTER_MODEL_API_KEY", chat_api_key),
        "ROUTER_MODEL_NAME": _env("ROUTER_MODEL_NAME", chat_model_name),
        "ROUTER_TEMPERATURE": _env_float("ROUTER_TEMPERATURE", 0.1),
        "EMBEDDING_MODEL_BASE_URL": _env(
            "EMBEDDING_MODEL_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ),
        "EMBEDDING_MODEL_API_KEY": _env("EMBEDDING_MODEL_API_KEY", ""),
        "EMBEDDING_MODEL_NAME": _env("EMBEDDING_MODEL_NAME", "text-embedding-v4"),
        "EMBEDDING_DIM": _env_int("EMBEDDING_DIM", 1024),
        # Optional LangSmith observability (off by default; always disabled in TESTING)
        "LANGSMITH_TRACING": langsmith_enabled,
        "LANGSMITH_API_KEY": langsmith_api_key,
        "LANGSMITH_PROJECT": _env("LANGSMITH_PROJECT", _env("LANGCHAIN_PROJECT", "youning-dev")),
        "LANGSMITH_ENDPOINT": _env(
            "LANGSMITH_ENDPOINT",
            _env("LANGCHAIN_ENDPOINT", "https://api.smith.langchain.com"),
        ),
        # Optional professional AI web search tool (Tavily or Bocha; disabled if no API key or in TESTING)
        "WEB_SEARCH_PROVIDER": _env("WEB_SEARCH_PROVIDER", "tavily").strip().lower(),
        "WEB_SEARCH_API_KEY": "" if testing else _env("WEB_SEARCH_API_KEY", "").strip(),
        "WEB_SEARCH_TIMEOUT_SECONDS": _env_float("WEB_SEARCH_TIMEOUT_SECONDS", 6.0),
        "WEB_SEARCH_MAX_RESULTS": _env_int("WEB_SEARCH_MAX_RESULTS", 4),
        # Optional Neo4j personal memory graph sidecar (always off in TESTING unless overridden)
        "NEO4J_ENABLED": False if testing else _env_bool("NEO4J_ENABLED", False),
        "NEO4J_URI": _env("NEO4J_URI", f"bolt://127.0.0.1:{_env_int('NEO4J_BOLT_PORT', 7688)}"),
        "NEO4J_USERNAME": _env("NEO4J_USERNAME", "neo4j"),
        "NEO4J_PASSWORD": _env("NEO4J_PASSWORD", ""),
        "NEO4J_TIMEOUT_SECONDS": _env_float("NEO4J_TIMEOUT_SECONDS", 2.0),
        # Conversation, memory pipeline & timeouts
        "SHORT_TERM_MAX_MESSAGES": _env_int("SHORT_TERM_MAX_MESSAGES", 14),
        "MEMORY_EXTRACTION_ENABLED": (
            False if testing else _env_bool("MEMORY_EXTRACTION_ENABLED", True)
        ),
        "SUMMARY_BATCH_MESSAGES": _env_int("SUMMARY_BATCH_MESSAGES", 4),
        # Calibrated semantic-purity & graph-seed thresholds (tuned via evals/run_eval.py for text-embedding-v4)
        "MEMORY_MIN_SIMILARITY": _env_float("MEMORY_MIN_SIMILARITY", 0.50),
        "MEMORY_RELATIVE_MARGIN": _env_float("MEMORY_RELATIVE_MARGIN", 0.20),
        "MEMORY_GRAPH_SEED_LIMIT": _env_int("MEMORY_GRAPH_SEED_LIMIT", 3),
        "LLM_TIMEOUT_SECONDS": _env_float("LLM_TIMEOUT_SECONDS", 45.0),
        "ROUTER_TIMEOUT_SECONDS": _env_float("ROUTER_TIMEOUT_SECONDS", 8.0),
        "BACKEND_HOST": _env("BACKEND_HOST", "127.0.0.1"),
        "BACKEND_PORT": _env_int("BACKEND_PORT", 5050),
    }


EMBEDDING_DIM = _env_int("EMBEDDING_DIM", 1024)

"""Optional, zero-overhead LangSmith tracing helpers (off by default, always off in tests)."""
from contextlib import contextmanager
import importlib.util
import os
from typing import Any, Iterator, Optional
from flask import current_app, has_app_context

_LANGSMITH_AVAILABLE = importlib.util.find_spec("langsmith") is not None


class _NoopRun:
    """Drop-in no-op run handle returned when LangSmith tracing is disabled."""

    def __init__(self) -> None:
        self.metadata: dict[str, Any] = {}
        self.outputs: Optional[dict[str, Any]] = None

    def end(self, *, outputs: Optional[dict[str, Any]] = None, error: Optional[str] = None) -> None:
        self.outputs = outputs


def _truthy(raw: Optional[str]) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "yes", "on")


def _valid_api_key(key: Optional[str]) -> bool:
    clean = (key or "").strip()
    return bool(clean) and not clean.startswith(("your-", "lsv2_your"))


def is_tracing_enabled(explicit: Optional[bool] = None) -> bool:
    """Return True only when LangSmith is installed, explicitly enabled, and not under tests."""
    if not _LANGSMITH_AVAILABLE:
        return False
    if explicit is False:
        return False
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if has_app_context():
        if current_app.config.get("TESTING"):
            return False
        if "LANGSMITH_TRACING" in current_app.config:
            return bool(current_app.config["LANGSMITH_TRACING"])

    flag = _truthy(os.environ.get("LANGSMITH_TRACING")) or _truthy(
        os.environ.get("LANGCHAIN_TRACING_V2")
    )
    api_key = os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY")
    return flag and _valid_api_key(api_key)


def get_tracing_project() -> str:
    if has_app_context() and current_app.config.get("LANGSMITH_PROJECT"):
        return str(current_app.config["LANGSMITH_PROJECT"])
    return (
        os.environ.get("LANGSMITH_PROJECT")
        or os.environ.get("LANGCHAIN_PROJECT")
        or "youning-dev"
    )


def wrap_openai_client(
    client: Any,
    *,
    enabled: Optional[bool] = None,
    chat_name: str = "OpenAI",
) -> Any:
    """Wrap an official OpenAI client with LangSmith tracing only when enabled."""
    if not is_tracing_enabled(explicit=enabled):
        return client
    try:
        from langsmith.wrappers import wrap_openai

        return wrap_openai(client, chat_name=chat_name)
    except Exception:  # pragma: no cover - observability must never break chat
        return client


@contextmanager
def trace_span(
    name: str,
    *,
    run_type: str = "chain",
    inputs: Optional[dict[str, Any]] = None,
    metadata: Optional[dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
    enabled: Optional[bool] = None,
) -> Iterator[Any]:
    """Context manager that opens a LangSmith span when enabled, or a zero-cost no-op otherwise."""
    if not is_tracing_enabled(explicit=enabled):
        yield _NoopRun()
        return

    from langsmith import trace

    with trace(
        name=name,
        run_type=run_type,
        inputs=inputs or {},
        metadata=metadata or {},
        tags=tags,
        project_name=get_tracing_project(),
    ) as run:
        yield run

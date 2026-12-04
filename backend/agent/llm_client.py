"""OpenAI-compatible LLM & Embedding client abstraction (Chat Completions + Pydantic + LangSmith)."""
from dataclasses import dataclass
import json
import re
from typing import Iterator, Literal, Optional, TypeVar
from openai import OpenAI
from pydantic import BaseModel, ValidationError
from .tracing import wrap_openai_client

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class StreamEvent:
    kind: Literal["text", "tool_calls"]
    text: str = ""
    tool_calls: tuple[ToolCallRequest, ...] = ()


class LLMError(RuntimeError):
    """Raised when an upstream LLM/Embedding call fails."""


class LLMConfigError(LLMError):
    """Raised when required API credentials are missing."""


@dataclass
class ModelSpec:
    base_url: str
    api_key: str
    model_name: str
    temperature: float = 0.85
    timeout: float = 45.0


def _extract_json_object(raw_text: str) -> dict:
    """Parse JSON safely even if a provider wraps it in markdown fences."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ValueError("Empty JSON response")
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object")
    return parsed


class LLMClient:
    """Thin, transparent adapter over OpenAI-compatible Chat & Embedding APIs."""

    def __init__(
        self,
        chat_spec: ModelSpec,
        router_spec: Optional[ModelSpec] = None,
        embedding_spec: Optional[ModelSpec] = None,
        embedding_dim: int = 1024,
        tracing_enabled: bool = False,
    ):
        self.chat_spec = chat_spec
        self.router_spec = router_spec or chat_spec
        self.embedding_spec = embedding_spec
        self.embedding_dim = embedding_dim
        self.tracing_enabled = tracing_enabled

    @classmethod
    def from_app_config(cls, config: dict) -> "LLMClient":
        chat_spec = ModelSpec(
            base_url=config["CHAT_MODEL_BASE_URL"],
            api_key=config["CHAT_MODEL_API_KEY"],
            model_name=config["CHAT_MODEL_NAME"],
            temperature=config["CHAT_TEMPERATURE"],
            timeout=config["LLM_TIMEOUT_SECONDS"],
        )
        router_spec = ModelSpec(
            base_url=config["ROUTER_MODEL_BASE_URL"],
            api_key=config["ROUTER_MODEL_API_KEY"],
            model_name=config["ROUTER_MODEL_NAME"],
            temperature=config["ROUTER_TEMPERATURE"],
            timeout=config["ROUTER_TIMEOUT_SECONDS"],
        )
        embedding_spec = ModelSpec(
            base_url=config["EMBEDDING_MODEL_BASE_URL"],
            api_key=config["EMBEDDING_MODEL_API_KEY"],
            model_name=config["EMBEDDING_MODEL_NAME"],
            timeout=config["LLM_TIMEOUT_SECONDS"],
        )
        return cls(
            chat_spec=chat_spec,
            router_spec=router_spec,
            embedding_spec=embedding_spec,
            embedding_dim=config["EMBEDDING_DIM"],
            tracing_enabled=bool(config.get("LANGSMITH_TRACING", False)),
        )

    def _build_client(self, spec: ModelSpec, label: str) -> OpenAI:
        if not spec.api_key or spec.api_key.startswith("your-"):
            raise LLMConfigError(
                f"尚未配置 {label} API Key，请在项目根目录 .env 中填写有效的密钥后重试。"
            )
        client = OpenAI(
            base_url=spec.base_url,
            api_key=spec.api_key,
            timeout=spec.timeout,
        )
        return wrap_openai_client(
            client,
            enabled=self.tracing_enabled,
            chat_name=f"{label}:{spec.model_name}",
        )

    def chat_json(
        self,
        messages: list[dict],
        *,
        use_router_model: bool = True,
        temperature: Optional[float] = None,
    ) -> dict:
        spec = self.router_spec if use_router_model else self.chat_spec
        client = self._build_client(spec, "ROUTER_MODEL" if use_router_model else "CHAT_MODEL")
        try:
            response = client.chat.completions.create(
                model=spec.model_name,
                messages=messages,
                temperature=spec.temperature if temperature is None else temperature,
                response_format={"type": "json_object"},
                stream=False,
            )
            content = response.choices[0].message.content or ""
            return _extract_json_object(content)
        except LLMConfigError:
            raise
        except Exception as exc:
            raise LLMError(f"JSON 模型调用失败: {exc}") from exc

    def chat_structured(
        self,
        messages: list[dict],
        response_model: type[TModel],
        *,
        use_router_model: bool = True,
        temperature: Optional[float] = None,
    ) -> TModel:
        """Call chat_json and validate the payload against a Pydantic v2 BaseModel."""
        raw = self.chat_json(
            messages,
            use_router_model=use_router_model,
            temperature=temperature,
        )
        try:
            return response_model.model_validate(raw)
        except ValidationError as exc:
            raise LLMError(f"结构化输出校验失败 ({response_model.__name__}): {exc}") from exc

    def chat_stream_events(
        self,
        messages: list[dict],
        *,
        temperature: Optional[float] = None,
        tools: Optional[list[dict]] = None,
    ) -> Iterator[StreamEvent]:
        """Stream text deltas immediately while aggregating any streamed tool_calls chunks by index."""
        spec = self.chat_spec
        client = self._build_client(spec, "CHAT_MODEL")
        kwargs = {
            "model": spec.model_name,
            "messages": messages,
            "temperature": spec.temperature if temperature is None else temperature,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        accumulated: dict[int, dict[str, str]] = {}
        try:
            stream = client.chat.completions.create(**kwargs)
            for chunk in stream:
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    yield StreamEvent(kind="text", text=text)

                raw_tool_calls = getattr(delta, "tool_calls", None)
                if raw_tool_calls:
                    for tc in raw_tool_calls:
                        idx = int(getattr(tc, "index", 0) or 0)
                        bucket = accumulated.setdefault(
                            idx,
                            {"id": f"call_{idx}", "name": "", "arguments": ""},
                        )
                        tc_id = getattr(tc, "id", None)
                        if tc_id:
                            bucket["id"] = str(tc_id)
                        fn = getattr(tc, "function", None)
                        if fn is not None:
                            fn_name = getattr(fn, "name", None)
                            if fn_name:
                                bucket["name"] += str(fn_name)
                            fn_args = getattr(fn, "arguments", None)
                            if fn_args:
                                bucket["arguments"] += str(fn_args)

            if accumulated:
                ordered = [
                    ToolCallRequest(
                        id=entry["id"],
                        name=entry["name"].strip(),
                        arguments=entry["arguments"] or "{}",
                    )
                    for _, entry in sorted(accumulated.items(), key=lambda kv: kv[0])
                    if entry["name"].strip()
                ]
                if ordered:
                    yield StreamEvent(kind="tool_calls", tool_calls=tuple(ordered))
        except LLMConfigError:
            raise
        except Exception as exc:
            raise LLMError(f"流式模型调用失败: {exc}") from exc

    def chat_stream(
        self,
        messages: list[dict],
        *,
        temperature: Optional[float] = None,
        tools: Optional[list[dict]] = None,
    ) -> Iterator[str]:
        spec = self.chat_spec
        client = self._build_client(spec, "CHAT_MODEL")
        kwargs = {
            "model": spec.model_name,
            "messages": messages,
            "temperature": spec.temperature if temperature is None else temperature,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools
        try:
            stream = client.chat.completions.create(**kwargs)
            for chunk in stream:
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    yield text
        except LLMConfigError:
            raise
        except Exception as exc:
            raise LLMError(f"流式模型调用失败: {exc}") from exc

    def embed(self, text: str) -> list[float]:
        if self.embedding_spec is None:
            raise LLMConfigError("未配置 Embedding 模型。")
        client = self._build_client(self.embedding_spec, "EMBEDDING_MODEL")
        try:
            kwargs = {
                "model": self.embedding_spec.model_name,
                "input": text,
                "encoding_format": "float",
            }
            if (
                "text-embedding-v3" in self.embedding_spec.model_name
                or "text-embedding-v4" in self.embedding_spec.model_name
            ):
                kwargs["dimensions"] = self.embedding_dim
            response = client.embeddings.create(**kwargs)
            return list(response.data[0].embedding)
        except LLMConfigError:
            raise
        except Exception as exc:
            raise LLMError(f"Embedding 调用失败: {exc}") from exc

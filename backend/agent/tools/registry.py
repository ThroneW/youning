"""Lightweight Pydantic-powered @tool registry with mode gating, context injection, and LangSmith spans."""
from dataclasses import dataclass
import inspect
import json
from typing import Any, Callable, Optional, get_type_hints
import uuid
from pydantic import BaseModel, ValidationError, create_model
from ..tracing import trace_span


@dataclass(frozen=True)
class ToolContext:
    """Server-side execution context injected into tools (never exposed to LLM schemas)."""

    user_id: uuid.UUID
    conversation_id: Optional[uuid.UUID] = None
    mode: str = "daily"


def _is_tool_context_param(param: inspect.Parameter, annotation: Any) -> bool:
    if annotation is ToolContext:
        return True
    if param.name == "ctx" and annotation in (inspect.Parameter.empty, Any, Optional[ToolContext]):
        return True
    return False


def _build_args_schema(
    func: Callable[..., Any],
    *,
    tool_name: str,
    explicit_schema: Optional[type[BaseModel]] = None,
) -> tuple[type[BaseModel], bool, bool]:
    """Inspect a tool handler and derive (args_schema, inject_context, pass_schema_model)."""
    sig = inspect.signature(func)
    try:
        hints = get_type_hints(func, include_extras=True)
    except Exception:
        hints = {}

    params = list(sig.parameters.values())
    inject_context = False
    if params:
        first = params[0]
        first_ann = hints.get(first.name, first.annotation)
        if _is_tool_context_param(first, first_ann):
            inject_context = True
            params = params[1:]

    if explicit_schema is not None:
        pass_schema_model = (
            len(params) == 1
            and isinstance(hints.get(params[0].name, params[0].annotation), type)
            and issubclass(hints.get(params[0].name, params[0].annotation), explicit_schema)
        )
        return explicit_schema, inject_context, pass_schema_model

    # If the sole non-ctx parameter is already a Pydantic BaseModel subclass, reuse it directly.
    if len(params) == 1:
        sole_ann = hints.get(params[0].name, params[0].annotation)
        if isinstance(sole_ann, type) and issubclass(sole_ann, BaseModel):
            return sole_ann, inject_context, True

    fields: dict[str, Any] = {}
    for param in params:
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        ann = hints.get(param.name, param.annotation)
        if ann is inspect.Parameter.empty:
            ann = Any
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param.name] = (ann, default)

    model_name = "".join(part.capitalize() for part in tool_name.split("_")) + "Args"
    schema = create_model(model_name, **fields)
    return schema, inject_context, False


def _clean_json_schema(schema: dict) -> dict:
    """Keep OpenAI function-calling parameters crisp and provider-compatible."""
    cleaned = dict(schema)
    cleaned.pop("title", None)
    cleaned.setdefault("type", "object")
    cleaned.setdefault("properties", {})
    return cleaned


@dataclass
class AgentTool:
    name: str
    description: str
    args_schema: type[BaseModel]
    handler: Callable[..., Any]
    allowed_modes: tuple[str, ...] = ("decide", "daily")
    inject_context: bool = False
    pass_schema_model: bool = False

    def to_openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _clean_json_schema(self.args_schema.model_json_schema()),
            },
        }

    def invoke(
        self,
        arguments: dict | str | None = None,
        *,
        ctx: Optional[ToolContext] = None,
    ) -> str:
        if isinstance(arguments, str):
            try:
                raw_args = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError as exc:
                return f"工具参数不是合法 JSON ({self.name}): {exc}"
        elif arguments is None:
            raw_args = {}
        elif isinstance(arguments, dict):
            raw_args = arguments
        else:
            return f"工具参数类型无效 ({self.name})"

        try:
            validated = self.args_schema.model_validate(raw_args)
        except ValidationError as exc:
            return f"工具参数校验失败 ({self.name}): {exc}"

        if self.inject_context and ctx is None:
            return f"工具 {self.name} 缺少服务端执行上下文。"

        payload = validated.model_dump()
        with trace_span(
            f"tool.{self.name}",
            run_type="tool",
            inputs=payload,
            metadata={"mode": ctx.mode if ctx else None},
        ) as run:
            try:
                if self.inject_context:
                    if self.pass_schema_model:
                        result = self.handler(ctx, validated)
                    else:
                        result = self.handler(ctx, **payload)
                else:
                    if self.pass_schema_model:
                        result = self.handler(validated)
                    else:
                        result = self.handler(**payload)
                output = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
                run.end(outputs={"output": output})
                return output
            except Exception as exc:
                err_text = f"工具执行失败 ({self.name}): {exc}"
                run.end(outputs={"error": err_text})
                return err_text


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, AgentTool] = {}

    def register(self, tool: AgentTool) -> AgentTool:
        self._tools[tool.name] = tool
        return tool

    def tool(
        self,
        func: Optional[Callable[..., Any]] = None,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        args_schema: Optional[type[BaseModel]] = None,
        allowed_modes: tuple[str, ...] = ("decide", "daily"),
    ):
        """Decorator that registers a Python function as an OpenAI-compatible Pydantic-validated tool."""

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            tool_name = (name or fn.__name__).strip()
            tool_desc = (description or inspect.getdoc(fn) or tool_name).strip()
            schema, inject_ctx, pass_model = _build_args_schema(
                fn,
                tool_name=tool_name,
                explicit_schema=args_schema,
            )
            self.register(
                AgentTool(
                    name=tool_name,
                    description=tool_desc,
                    args_schema=schema,
                    handler=fn,
                    allowed_modes=tuple(allowed_modes),
                    inject_context=inject_ctx,
                    pass_schema_model=pass_model,
                )
            )
            return fn

        if func is not None:
            return decorator(func)
        return decorator

    def get(self, name: str) -> Optional[AgentTool]:
        return self._tools.get(name)

    def schemas_for_mode(self, mode: str) -> list[dict]:
        return [
            t.to_openai_schema()
            for t in self._tools.values()
            if mode in t.allowed_modes
        ]

    def execute(
        self,
        name: str,
        arguments: dict | str | None = None,
        *,
        ctx: Optional[ToolContext] = None,
        mode: Optional[str] = None,
    ) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"未找到工具: {name}"
        effective_mode = mode or (ctx.mode if ctx is not None else None)
        if effective_mode is not None and effective_mode not in tool.allowed_modes:
            return f"当前对话模式 ({effective_mode}) 不允许调用工具: {name}"
        return tool.invoke(arguments, ctx=ctx)


default_tool_registry = ToolRegistry()
tool = default_tool_registry.tool

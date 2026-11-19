"""Lightweight tool registry skeleton (ready for Milestone 3 web search / MCP tools)."""
from dataclasses import dataclass
from typing import Callable


@dataclass
class AgentTool:
    name: str
    description: str
    parameters: dict
    handler: Callable[..., str]
    allowed_modes: tuple[str, ...] = ("decide", "daily")

    def to_openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, AgentTool] = {}

    def register(self, tool: AgentTool) -> None:
        self._tools[tool.name] = tool

    def schemas_for_mode(self, mode: str) -> list[dict]:
        return [
            t.to_openai_schema()
            for t in self._tools.values()
            if mode in t.allowed_modes
        ]

    def execute(self, name: str, arguments: dict) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"未找到工具: {name}"
        return tool.handler(**arguments)


default_tool_registry = ToolRegistry()

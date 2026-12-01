"""工具注册表：唯一的工具事实源。

设计要点：
- Registry 即白名单：执行器按名精确查表，查不到直接拒绝，模型无法"幻觉"出工具；
- JSON Schema 由 Pydantic 参数模型自动生成，参数校验与文档同源；
- P0 阶段只登记只读工具（readonly=True），写工具需等确认流落地后再注册。
"""
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel

from app.core.config import settings


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[..., dict]
    readonly: bool = True

    def openai_schema(self) -> dict:
        """转换成 OpenAI tools 数组中的单个元素。"""
        params = self.args_model.model_json_schema()
        params.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": params,
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        if spec.name in self._tools:
            raise ValueError(f"工具重复注册：{spec.name}")
        self._tools[spec.name] = spec
        return spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def enabled(self) -> list[ToolSpec]:
        """按 AGENT_TOOL_ALLOWLIST 过滤后的可用工具（空配置=全部）。

        白名单在两个地方同时生效：发给模型的 schema 与执行前的 guard，
        保证"模型看不到"和"执行不了"是一致的。
        """
        allow = settings.agent_tool_allowlist
        if not allow:
            return self.all()
        return [s for s in self._tools.values() if s.name in allow]

    def names(self) -> list[str]:
        return [s.name for s in self.enabled()]

    def openai_schemas(self) -> list[dict]:
        return [spec.openai_schema() for spec in self.enabled()]


registry = ToolRegistry()

"""工具注册表：同一份工具，两种消费方式。

- `get_all()`       → 给简单任务（LangChain SimpleAgent 的 tools=...）
- `as_graph_nodes()` → 给复杂任务（LangGraph WorkflowAgent 的节点）

这是整个架构里「工具复用」的落地点。
"""

from __future__ import annotations

from typing import Any, Callable

from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool


class ToolRegistry:
    """工具注册表。"""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}
        self._sources: dict[str, str] = {}

    def register(self, tool: BaseTool, source: str = "builtin") -> None:
        """注册一个工具（LangChain BaseTool）。source：knowledge / mcp / custom / builtin。"""
        self._tools[tool.name] = tool
        self._sources[tool.name] = source

    def unregister(self, name: str) -> bool:
        """注销一个工具（自定义工具 / MCP 断开时用）。"""
        self._sources.pop(name, None)
        return self._tools.pop(name, None) is not None

    def get_all(self) -> list[BaseTool]:
        """给 SimpleAgent 的 tools 参数用。"""
        return list(self._tools.values())

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def count(self) -> int:
        return len(self._tools)

    def source_of(self, name: str) -> str | None:
        """返回工具来源；工具不存在返回 None。"""
        return self._sources.get(name)

    def list_info(self) -> list[dict[str, str]]:
        """给管理接口用的工具清单。"""
        return [
            {
                "name": tool.name,
                "description": (tool.description or "").strip(),
                "source": self._sources.get(tool.name, "builtin"),
            }
            for tool in self._tools.values()
        ]

    def as_graph_nodes(self) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
        """给 WorkflowAgent 用：把每个工具包成 LangGraph 节点函数。

        节点约定：从 state["messages"] 的最后一条取文本，调用工具，
        把结果作为 AIMessage 追加进 messages。
        """
        return {name: self._make_node_fn(tool) for name, tool in self._tools.items()}

    @staticmethod
    def _make_node_fn(tool: BaseTool) -> Callable[[dict[str, Any]], dict[str, Any]]:
        def node(state: dict[str, Any]) -> dict[str, Any]:
            messages = state.get("messages") or []
            if not messages:
                return {"messages": [AIMessage(content="缺少输入，无法调用工具。")]}
            last = messages[-1]
            text = getattr(last, "content", str(last))
            try:
                result = tool.invoke(text)
            except Exception as exc:  # 工具调用失败不让整张图崩掉
                return {"messages": [AIMessage(content=f"工具 {tool.name} 调用失败：{exc}")]}
            # content_and_artifact 格式的工具会返回 ToolMessage，取它的 content
            content = getattr(result, "content", result)
            return {"messages": [AIMessage(content=str(content))]}

        node.__name__ = f"tool_{tool.name}"
        return node

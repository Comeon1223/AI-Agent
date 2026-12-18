"""工具节点：把某个工具（Registry 里的或 MCP 的）包装成图节点。"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage

from ..tools.mcp_client import MCPClient
from ..tools.registry import ToolRegistry
from .base import WorkflowNode


class ToolNode(WorkflowNode):
    """工具节点。既可以调 ToolRegistry 里的工具，也可以调 MCP 工具。"""

    def __init__(
        self,
        name: str,
        tool_name: str,
        registry: ToolRegistry | None = None,
        mcp_client: MCPClient | None = None,
    ) -> None:
        super().__init__(name)
        self.tool_name = tool_name
        self._registry = registry
        self._mcp_client = mcp_client

    def execute(self, state: dict) -> dict:
        messages = state.get("messages") or []
        text = getattr(messages[-1], "content", str(messages[-1])) if messages else ""
        try:
            result = self._invoke_tool(str(text))
        except Exception as exc:  # 工具失败不让整张图崩掉
            result = f"工具 {self.tool_name} 调用失败：{exc}"
        return {"messages": [AIMessage(content=str(result))]}

    def _invoke_tool(self, text: str) -> str:
        if self._registry is not None:
            tool = self._registry.get(self.tool_name)
            if tool is not None:
                result = tool.invoke(text)
                return str(getattr(result, "content", result))  # ToolMessage 时取 content
        if self._mcp_client is not None:
            return self._call_mcp(text)
        raise RuntimeError(f"找不到工具：{self.tool_name}")

    def _call_mcp(self, text: str) -> str:
        """MCPClient 的 call_tool 是异步的，这里做同步桥接。"""
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        args: dict[str, Any] = {"query": text}
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._mcp_client.call_tool(self.tool_name, args)).content

        # 已经在事件循环里（比如 LangGraph 异步执行）→ 放到线程里跑
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                lambda: asyncio.run(self._mcp_client.call_tool(self.tool_name, args))
            ).result().content

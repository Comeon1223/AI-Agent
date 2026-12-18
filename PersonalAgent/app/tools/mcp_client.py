"""MCP 客户端：对上层提供「列工具 / 调工具」的统一接口。

它只依赖 MCPTransport 接口，不关心底层是 stdio、SSE 还是 Streamable HTTP。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .result import ToolResult
from .transport import MCPTransport, StdioTransport, SseTransport, StreamableHttpTransport


@dataclass
class ToolDef:
    """MCP 工具描述（来自 tools/list）。"""

    name: str
    description: str = ""
    input_schema: dict = field(default_factory=dict)


class MCPClient:
    """MCP 客户端。"""

    def __init__(self, transport: MCPTransport) -> None:
        self._transport = transport
        self._session: Any = None
        self._session_id: str = ""

    async def connect(self, config: dict[str, Any] | None = None) -> None:
        """建立会话。config 可携带 session_id 等元信息。"""
        self._session = await self._transport.connect()
        if config:
            self._session_id = str(config.get("session_id", ""))

    async def list_tools(self) -> list[ToolDef]:
        """列出 MCP Server 提供的工具。"""
        if self._session is None:
            raise RuntimeError("MCPClient 尚未 connect()")
        result = await self._session.list_tools()
        tools: list[ToolDef] = []
        for tool in getattr(result, "tools", []):
            tools.append(
                ToolDef(
                    name=tool.name,
                    description=getattr(tool, "description", "") or "",
                    input_schema=getattr(tool, "inputSchema", {}) or {},
                )
            )
        return tools

    async def call_tool(self, name: str, args: dict | None = None) -> ToolResult:
        """调用一个 MCP 工具，返回统一 ToolResult。"""
        if self._session is None:
            raise RuntimeError("MCPClient 尚未 connect()")
        result = await self._session.call_tool(name, args or {})
        content = "\n".join(
            getattr(part, "text", str(part)) for part in (getattr(result, "content", []) or [])
        )
        is_error = bool(getattr(result, "isError", False))
        return ToolResult(content=content, is_error=is_error)

    async def as_langchain_tools(self) -> list:
        """把当前 MCP 会话的工具转成 LangChain 工具，可直接注册进 ToolRegistry。"""
        if self._session is None:
            raise RuntimeError("MCPClient 尚未 connect()")
        from langchain_mcp_adapters.tools import load_mcp_tools

        return await load_mcp_tools(self._session)

    async def close(self) -> None:
        await self._transport.close()
        self._session = None


def build_transport(settings) -> MCPTransport:
    """按配置挑一种传输方式（工厂只此一处，新增传输时在这里加分支）。

    配置不完整时抛出明确的 ValueError —— 启动时就能看到原因，而不是等调用时才炸。
    """
    name = (settings.mcp_transport or "").strip().lower()
    if name == "stdio":
        if not settings.mcp_stdio_command:
            raise ValueError("PA_MCP_TRANSPORT=stdio 需要配置 PA_MCP_STDIO_COMMAND")
        return StdioTransport(command=settings.mcp_stdio_command)
    if name == "sse":
        if not settings.mcp_sse_url:
            raise ValueError("PA_MCP_TRANSPORT=sse 需要配置 PA_MCP_SSE_URL")
        return SseTransport(url=settings.mcp_sse_url)
    if name in {"streamable_http", "streamable-http", "http"}:
        if not settings.mcp_http_url:
            raise ValueError("PA_MCP_TRANSPORT=streamable_http 需要配置 PA_MCP_HTTP_URL")
        return StreamableHttpTransport(url=settings.mcp_http_url)
    if not name:
        raise ValueError("未配置 PA_MCP_TRANSPORT（stdio / sse / streamable_http；留空表示不启用 MCP）")
    raise ValueError(f"未知 MCP 传输方式: {name}")

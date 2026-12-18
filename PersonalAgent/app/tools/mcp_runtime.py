"""MCP 运行时：管理「启动时连 MCP、注册工具、退出时关闭」的生命周期。

- 未配置（PA_MCP_TRANSPORT 为空）→ 返回 None，不启用 MCP
- 配了但缺必填项 → ValueError（启动时暴露，而不是等调用才炸）
- 连上后：list_tools → 转 LangChain 工具 → 注册进 ToolRegistry
"""

from __future__ import annotations

from ..config import Settings
from .mcp_client import MCPClient, build_transport
from .registry import ToolRegistry


class MCPRuntime:
    """持有 MCP 连接的生命周期。"""

    def __init__(self, client: MCPClient, tool_names: list[str]) -> None:
        self.client = client
        self.tool_names = tool_names

    @classmethod
    async def start(cls, settings: Settings, registry: ToolRegistry) -> "MCPRuntime | None":
        """按配置连接 MCP 并注册工具；未配置时返回 None。"""
        if not (settings.mcp_transport or "").strip():
            return None

        transport = build_transport(settings)
        client = MCPClient(transport)
        await client.connect()
        try:
            tools = await client.as_langchain_tools()
        except Exception:
            await client.close()  # 加载工具失败也要把连接关掉，避免泄漏
            raise

        for tool in tools:
            registry.register(tool, source="mcp")
        return cls(client=client, tool_names=[tool.name for tool in tools])

    async def close(self) -> None:
        await self.client.close()

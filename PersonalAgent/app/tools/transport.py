"""MCP 传输层：一条 MCPTransport = 一种「怎么连上 MCP 服务」。

三种实现共用同一个接口，上层 MCPClient 只依赖接口：
- StdioTransport            本地子进程，stdin/stdout 通信（默认，最简单）
- SseTransport              远程，旧版 HTTP+SSE（两个端点）
- StreamableHttpTransport   远程，新版单端点 POST（当前主推）

新增传输方式 = 新增一个 MCPTransport 子类，不用改 MCPClient。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import AsyncExitStack
from typing import Any


class MCPTransport(ABC):
    """MCP 传输通道抽象。"""

    @abstractmethod
    async def connect(self) -> Any:
        """建立连接并返回已初始化的 ClientSession。"""

    @abstractmethod
    async def close(self) -> None:
        """关闭连接，释放资源。"""


class _SdkTransport(MCPTransport):
    """基于官方 mcp SDK 的通用实现骨架：子类只需实现 `_open_session`。"""

    def __init__(self) -> None:
        self._stack: AsyncExitStack | None = None
        self._session: Any = None

    async def connect(self) -> Any:
        from mcp import ClientSession

        self._stack = AsyncExitStack()
        read, write = await self._open_session(self._stack)
        session = await self._stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        self._session = session
        return session

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
        self._session = None

    @abstractmethod
    async def _open_session(self, stack: AsyncExitStack):
        """打开底层读写流，返回 (read, write)。"""


class StdioTransport(_SdkTransport):
    """本地子进程：启动一个 MCP Server，通过 stdin/stdout 通信。"""

    def __init__(self, command: str, args: list[str] | None = None, env: dict[str, str] | None = None) -> None:
        super().__init__()
        if not command:
            raise ValueError("StdioTransport 需要 command")
        self._command = command
        self._args = args or []
        self._env = env

    async def _open_session(self, stack: AsyncExitStack):
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=self._command, args=self._args, env=self._env)
        return await stack.enter_async_context(stdio_client(params))


class SseTransport(_SdkTransport):
    """远程：旧版 HTTP+SSE 双端点（GET 长连接 + POST /message）。"""

    def __init__(self, url: str, headers: dict[str, str] | None = None, timeout: float = 30.0) -> None:
        super().__init__()
        if not url:
            raise ValueError("SseTransport 需要 url")
        self._url = url
        self._headers = headers
        self._timeout = timeout

    async def _open_session(self, stack: AsyncExitStack):
        from mcp.client.sse import sse_client

        return await stack.enter_async_context(
            sse_client(url=self._url, headers=self._headers, timeout=self._timeout)
        )


class StreamableHttpTransport(_SdkTransport):
    """远程：新版 Streamable HTTP 单端点（POST，响应 JSON 或 SSE 流）。"""

    def __init__(self, url: str, headers: dict[str, str] | None = None, timeout: float = 30.0) -> None:
        super().__init__()
        if not url:
            raise ValueError("StreamableHttpTransport 需要 url")
        self._url = url
        self._headers = headers
        self._timeout = timeout

    async def _open_session(self, stack: AsyncExitStack):
        from mcp.client.streamable_http import streamablehttp_client

        read, write, _ = await stack.enter_async_context(
            streamablehttp_client(url=self._url, headers=self._headers, timeout=self._timeout)
        )
        return read, write

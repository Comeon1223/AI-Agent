"""多 MCP 服务运行时管理器。

设计要点：
- 每个 MCP 服务独立连接、独立注销工具，互不影响；工具重名时后来者自动加 `{server_id}__` 前缀
- 每个服务的连接由专属后台任务持有（connect / close 都在同一任务内完成），
  规避 MCP SDK（anyio cancel scope）跨任务关闭时抛 "Attempted to exit cancel scope in a different task"
- 断开是幂等的：未连接时调用不报错；底层关闭抛任何异常（含 CancelledError）都会被吞掉并照常注销工具
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from types import SimpleNamespace

from .mcp_client import MCPClient, build_transport
from .mcp_runtime import MCPRuntime
from .mcp_servers import MCPServerDef, MCPServerStore
from .registry import ToolRegistry


@dataclass
class _ActiveServer:
    """一个已连接服务的运行时句柄。"""

    runtime: MCPRuntime
    task: asyncio.Task
    stop: asyncio.Event


class MCPManager:
    """管理多个 MCP 服务连接。"""

    def __init__(self, store: MCPServerStore, registry: ToolRegistry) -> None:
        self.store = store
        self.registry = registry
        self._servers: dict[str, _ActiveServer] = {}
        self._errors: dict[str, str] = {}

    # ---------- 查询 ----------
    def server(self, server_id: str) -> dict | None:
        defn = self.store.get(server_id)
        if defn is None:
            return None
        active = self._servers.get(server_id)
        return {
            "id": defn.id,
            "name": defn.name,
            "transport": defn.transport,
            "command": defn.command,
            "url": defn.url,
            "enabled": defn.enabled,
            "connected": active is not None,
            "tools": list(active.runtime.tool_names) if active else [],
            "error": self._errors.get(server_id, ""),
        }

    def servers(self) -> list[dict]:
        return [item for item in (self.server(defn.id) for defn in self.store.list()) if item is not None]

    def is_connected(self, server_id: str) -> bool:
        return server_id in self._servers

    # ---------- 内部工具 ----------
    def _unique_tool_name(self, original: str, server_id: str) -> str:
        """工具原名未被占用则保留；冲突时加服务前缀（再加序号兜底）。"""
        original = original or "tool"
        if self.registry.get(original) is None:
            return original
        prefix = re.sub(r"[^A-Za-z0-9_-]", "_", server_id)[:20] or "mcp"
        base = f"{prefix}__{original}"[:60]
        candidate = base
        index = 2
        while self.registry.get(candidate) is not None:
            candidate = f"{base}_{index}"[:64]
            index += 1
        return candidate

    @staticmethod
    def _options(defn: MCPServerDef) -> SimpleNamespace:
        return SimpleNamespace(
            mcp_transport=defn.transport,
            mcp_stdio_command=defn.command if defn.transport == "stdio" else "",
            mcp_sse_url=defn.url if defn.transport == "sse" else "",
            mcp_http_url=defn.url if defn.transport == "streamable_http" else "",
        )

    @staticmethod
    async def _wait_task(task: asyncio.Task, timeout: float = 5.0) -> None:
        """等专属任务结束；超时就取消，任何异常都不外抛。"""
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except asyncio.TimeoutError:
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=1.0)
            except BaseException:
                pass
        except BaseException:
            pass

    async def _owner(self, server_id: str, defn: MCPServerDef, ready: asyncio.Future, stop: asyncio.Event) -> None:
        """单服务专属任务：连接 → 注册工具 → 等待断开信号 → 在同一任务里关闭连接。"""
        client: MCPClient | None = None
        try:
            client = MCPClient(build_transport(self._options(defn)))
            await client.connect()
            tools = await client.as_langchain_tools()
        except BaseException as exc:  # 含 asyncio.CancelledError（SDK 连接失败的常见形态）
            if client is not None:
                try:
                    await client.close()
                except BaseException:
                    pass
            if not ready.done():
                ready.set_exception(RuntimeError(f"MCP 连接失败：{exc}"))
            return

        registered: list[str] = []
        try:
            for tool in tools:
                name = self._unique_tool_name(tool.name, server_id)
                item = tool if name == tool.name else tool.model_copy(update={"name": name})
                self.registry.register(item, source="mcp")
                registered.append(name)
        except BaseException as exc:
            for name in registered:
                self.registry.unregister(name)
            try:
                await client.close()
            except BaseException:
                pass
            if not ready.done():
                ready.set_exception(RuntimeError(f"MCP 工具注册失败：{exc}"))
            return

        active = _ActiveServer(
            runtime=MCPRuntime(client=client, tool_names=registered),
            task=asyncio.current_task(),  # type: ignore[arg-type]
            stop=stop,
        )
        self._servers[server_id] = active
        if not ready.done():
            ready.set_result(registered)

        try:
            await stop.wait()
        except asyncio.CancelledError:
            pass
        finally:
            if self._servers.get(server_id) is active:
                self._servers.pop(server_id, None)
            try:
                await client.close()
            except BaseException:
                pass

    async def _drop_connection(self, server_id: str) -> None:
        """只断开并注销指定服务的工具；不抛任何异常。"""
        active = self._servers.pop(server_id, None)
        if active is None:
            return
        names = list(active.runtime.tool_names)
        active.stop.set()
        await self._wait_task(active.task)
        for name in names:
            self.registry.unregister(name)

    # ---------- 对外操作 ----------
    async def connect(self, server_id: str) -> dict:
        """连接指定服务（先替换该服务自己的旧连接，不影响其它服务）。失败抛 RuntimeError 并记录 error。"""
        defn = self.store.get(server_id)
        if defn is None:
            raise KeyError(f"MCP 服务不存在：{server_id}")
        await self._drop_connection(server_id)
        self._errors.pop(server_id, None)

        ready: asyncio.Future = asyncio.get_running_loop().create_future()
        stop = asyncio.Event()
        task = asyncio.create_task(self._owner(server_id, defn, ready, stop))
        try:
            await ready
        except asyncio.CancelledError:
            stop.set()
            await self._wait_task(task)
            raise
        except Exception as exc:
            stop.set()
            await self._wait_task(task)
            message = str(exc) or "MCP 连接失败"
            self._errors[server_id] = message
            raise RuntimeError(message) from None
        return self.server(server_id) or {}

    async def disconnect(self, server_id: str) -> dict | None:
        """断开指定服务：幂等，不抛异常（未连接、底层关闭出错都不影响）。"""
        await self._drop_connection(server_id)
        self._errors.pop(server_id, None)
        return self.server(server_id)

    async def remove(self, server_id: str) -> bool:
        if self.store.get(server_id) is None:
            return False
        await self._drop_connection(server_id)
        self._errors.pop(server_id, None)
        self.store.remove(server_id)
        return True

    # ---------- 生命周期 ----------
    async def connect_enabled(self) -> None:
        """启动时连接所有启用（enabled=True）的服务；单个失败不影响其它服务。"""
        for defn in self.store.list():
            if not defn.enabled:
                continue
            try:
                await self.connect(defn.id)
            except Exception:
                continue

    async def close_all(self) -> None:
        for server_id in list(self._servers):
            await self._drop_connection(server_id)

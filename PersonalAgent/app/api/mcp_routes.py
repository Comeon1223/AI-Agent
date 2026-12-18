"""MCP 服务管理 API：多服务列表 / 新增 / 编辑 / 删除 / 连接 / 断开。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .state import AppState, refresh_agents


class ServerBody(BaseModel):
    name: str | None = None
    transport: str | None = None  # stdio / sse / streamable_http
    command: str | None = None  # stdio 用
    url: str | None = None  # sse / streamable_http 用
    enabled: bool | None = None


def build_mcp_router(state: AppState) -> APIRouter:
    router = APIRouter(prefix="/api/mcp", tags=["mcp"])

    def _manager():
        manager = getattr(state, "mcp_manager", None)
        if manager is None:
            raise HTTPException(503, "MCP 管理器不可用")
        return manager

    @router.get("/servers")
    def list_servers() -> dict:
        return {"items": _manager().servers()}

    @router.post("/servers")
    async def add_server(body: ServerBody) -> dict:
        manager = _manager()
        payload = body.model_dump(exclude_none=True)
        payload.setdefault("transport", "streamable_http")
        try:
            defn = manager.store.add(payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            await manager.connect(defn.id)
        except Exception:
            pass  # 保存成功但连接失败：错误写在 server.error，前端照常看到该服务
        refresh_agents(state)
        return {"ok": True, "server": manager.server(defn.id)}

    @router.patch("/servers/{server_id}")
    async def update_server(server_id: str, body: ServerBody) -> dict:
        manager = _manager()
        try:
            defn = manager.store.update(server_id, body.model_dump(exclude_none=True))
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if defn.enabled:
            try:
                await manager.connect(defn.id)
            except Exception:
                pass  # 连接失败记录在 server.error
        else:
            await manager.disconnect(defn.id)
        refresh_agents(state)
        return {"ok": True, "server": manager.server(defn.id)}

    @router.delete("/servers/{server_id}")
    async def delete_server(server_id: str) -> dict:
        manager = _manager()
        if not await manager.remove(server_id):
            raise HTTPException(404, f"MCP 服务不存在：{server_id}")
        refresh_agents(state)
        return {"ok": True, "items": manager.servers()}

    @router.post("/servers/{server_id}/connect")
    async def connect_server(server_id: str) -> dict:
        manager = _manager()
        if manager.store.get(server_id) is None:
            raise HTTPException(404, f"MCP 服务不存在：{server_id}")
        try:
            await manager.connect(server_id)
        except Exception:
            pass  # 错误在 server.error 中返回，便于前端展示，不抛 500
        refresh_agents(state)
        return {"ok": True, "server": manager.server(server_id)}

    @router.post("/servers/{server_id}/disconnect")
    async def disconnect_server(server_id: str) -> dict:
        manager = _manager()
        if manager.store.get(server_id) is None:
            raise HTTPException(404, f"MCP 服务不存在：{server_id}")
        await manager.disconnect(server_id)  # 幂等：未连接、关闭抛错都不会让接口失败
        refresh_agents(state)
        return {"ok": True, "server": manager.server(server_id)}

    @router.get("/status")
    def status() -> dict:
        """兼容旧接口：聚合所有服务状态。"""
        items = _manager().servers()
        return {
            "connected": any(item["connected"] for item in items),
            "tools": [tool for item in items for tool in item["tools"]],
            "servers": items,
        }

    return router

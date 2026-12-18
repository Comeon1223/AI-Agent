"""工具管理 API：列出 / 新增自定义 HTTP 工具 / 删除自定义工具。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..tools.custom import CustomToolError, make_http_tool, validate_spec
from .state import AppState, refresh_agents


class CustomToolBody(BaseModel):
    name: str = Field(..., description="工具名（字母/数字/下划线）")
    description: str = ""
    method: str = "GET"
    url: str = ""
    param: str = "query"


def build_tools_router(state: AppState) -> APIRouter:
    router = APIRouter(prefix="/api/tools", tags=["tools"])

    @router.get("")
    def list_tools() -> dict:
        return {"tools": state.registry.list_info()}

    @router.post("")
    def add_tool(body: CustomToolBody) -> dict:
        try:
            validated = validate_spec(body.model_dump())
        except CustomToolError as exc:
            raise HTTPException(400, str(exc)) from exc

        existing_source = state.registry.source_of(validated["name"])
        if existing_source is not None and existing_source != "custom":
            raise HTTPException(400, f"工具名 {validated['name']} 已被 {existing_source} 工具占用")

        spec = state.custom_store.add(validated)
        state.registry.register(make_http_tool(spec), source="custom")
        refresh_agents(state)  # 让已缓存的 SimpleAgent 重新建图，取到新工具
        return {"ok": True, "tool": {"name": spec["name"], "description": spec["description"], "source": "custom"}}

    @router.delete("/{name}")
    def remove_tool(name: str) -> dict:
        source = state.registry.source_of(name)
        if source is None:
            raise HTTPException(404, "工具不存在")
        if source != "custom":
            raise HTTPException(400, "只能删除自定义工具（内置 / 知识库 / MCP 工具不能删）")

        state.custom_store.remove(name)
        state.registry.unregister(name)
        refresh_agents(state)
        return {"ok": True}

    return router

"""长期记忆管理 API：画像、记忆条目 CRUD、语义搜索。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .state import AppState


class ProfileBody(BaseModel):
    profile: str = ""


class ItemBody(BaseModel):
    text: str = ""
    kind: str = "note"
    importance: int = 3


class ItemPatchBody(BaseModel):
    text: str | None = None
    kind: str | None = None
    importance: int | None = None


class SearchBody(BaseModel):
    query: str = ""
    top_k: int = 5


def build_memory_router(state: AppState) -> APIRouter:
    router = APIRouter(prefix="/api/memory", tags=["memory"])

    def _service():
        service = getattr(state, "memory_service", None)
        if service is None:
            raise HTTPException(503, "记忆服务不可用")
        return service

    @router.get("")
    def get_memory() -> dict:
        service = _service()
        return {
            "enabled": service.enabled(),
            "profile": service.store.get_profile(),
            "items": service.store.list_items(),
        }

    @router.put("/profile")
    def save_profile(body: ProfileBody) -> dict:
        service = _service()
        profile = service.store.set_profile(body.profile)
        return {"ok": True, "profile": profile}

    @router.post("/items")
    def add_item(body: ItemBody) -> dict:
        service = _service()
        try:
            item = service.add_memory(body.text, kind=body.kind, importance=body.importance, source="manual")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "item": item}

    @router.delete("/items")
    def clear_items() -> dict:
        service = _service()
        count = service.clear_memories()
        return {"ok": True, "cleared": count}

    @router.patch("/items/{item_id}")
    def update_item(item_id: str, body: ItemPatchBody) -> dict:
        service = _service()
        patch = body.model_dump(exclude_none=True)
        try:
            item = service.update_memory(item_id, patch)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if item is None:
            raise HTTPException(404, f"记忆不存在：{item_id}")
        return {"ok": True, "item": item}

    @router.delete("/items/{item_id}")
    def delete_item(item_id: str) -> dict:
        service = _service()
        if not service.delete_memory(item_id):
            raise HTTPException(404, f"记忆不存在：{item_id}")
        return {"ok": True}

    @router.post("/search")
    async def search_memory(body: SearchBody) -> dict:
        service = _service()
        query = body.query.strip()
        if not query:
            raise HTTPException(400, "搜索内容不能为空")
        results = await service.search_memories(query, top_k=max(1, min(20, body.top_k)))
        return {"results": results}

    return router

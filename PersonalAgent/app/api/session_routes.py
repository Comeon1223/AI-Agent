"""对话会话管理 API：列表 / 详情 / 重命名 / 删除 / 文件夹分组。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .state import AppState


def _open_local_directory(path: Path) -> bool:
    """在系统文件管理器中打开目录（仅本机桌面环境有效）。"""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


class RenameBody(BaseModel):
    title: str = ""
    folder_id: str | None = None


class FolderCreateBody(BaseModel):
    name: str = ""
    local_path: str = ""


class FolderUpdateBody(BaseModel):
    name: str | None = None
    local_path: str | None = None


def build_session_router(state: AppState) -> APIRouter:
    router = APIRouter(tags=["sessions"])

    def _store():
        store = getattr(state, "session_store", None)
        if store is None:
            raise HTTPException(503, "会话存储不可用")
        return store

    @router.get("/api/sessions")
    def list_sessions() -> dict:
        store = _store()
        return {"items": store.list(), "folders": store.list_folders()}

    # ---------- 文件夹（会话分组） ----------
    @router.get("/api/session-folders")
    def list_folders() -> dict:
        return {"items": _store().list_folders()}

    @router.post("/api/session-folders")
    def create_folder(body: FolderCreateBody) -> dict:
        try:
            folder = _store().create_folder(body.name, body.local_path)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "folder": folder}

    @router.patch("/api/session-folders/{folder_id}")
    def update_folder(folder_id: str, body: FolderUpdateBody) -> dict:
        try:
            folder = _store().update_folder(folder_id, name=body.name, local_path=body.local_path)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "folder": folder}

    @router.delete("/api/session-folders/{folder_id}")
    def delete_folder(folder_id: str) -> dict:
        try:
            _store().delete_folder(folder_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True}

    @router.post("/api/session-folders/{folder_id}/open")
    def open_folder(folder_id: str) -> dict:
        """在系统文件管理器中打开该文件夹关联的本地目录（仅归类定位用，不改动智能体文件沙箱）。"""
        store = _store()
        folder = store.get_folder(folder_id)
        if folder is None:
            raise HTTPException(404, f"文件夹不存在：{folder_id}")
        local_path = str(folder.get("local_path") or "").strip()
        if not local_path:
            raise HTTPException(400, "该文件夹未关联本地目录")
        path = Path(local_path).expanduser()
        if not path.exists() or not path.is_dir():
            raise HTTPException(400, f"本地目录不存在或不是文件夹：{local_path}")
        if not _open_local_directory(path):
            raise HTTPException(500, "无法打开本地目录（请确认运行在桌面环境）")
        return {"ok": True, "path": str(path)}

    @router.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict:
        store = _store()
        data = store.get(session_id)
        if data is None:
            raise HTTPException(404, f"会话不存在：{session_id}")
        result = dict(data)
        result["folder_id"] = store.folder_of(session_id)
        return result

    @router.patch("/api/sessions/{session_id}")
    def update_session(session_id: str, body: RenameBody) -> dict:
        store = _store()
        data = store.get(session_id)
        if data is None:
            raise HTTPException(404, f"会话不存在：{session_id}")
        if body.title.strip():
            store.rename(session_id, body.title)
        if body.folder_id is not None:
            try:
                store.assign_folder(session_id, body.folder_id)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
        data = store.get(session_id) or data
        return {
            "ok": True,
            "id": session_id,
            "title": data.get("title", ""),
            "folder_id": store.folder_of(session_id),
        }

    @router.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict:
        if not _store().delete(session_id):
            raise HTTPException(404, f"会话不存在：{session_id}")
        return {"ok": True}

    return router

"""知识库管理 API：上传 / 列表 / 检索测试 / 删除 / 清空。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from .state import AppState

_ALLOWED_SUFFIXES = {".md", ".markdown", ".txt", ".pdf"}
_MAX_UPLOAD_BYTES = 20 * 1024 * 1024


class SearchBody(BaseModel):
    query: str
    top_k: int | None = None


def build_knowledge_router(state: AppState) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

    def _documents() -> list[dict]:
        data_dir = Path(state.settings.data_dir)
        ingested = set(state.knowledge.list_doc_ids())
        docs: list[dict] = []
        if data_dir.exists():
            for path in sorted(data_dir.iterdir()):
                if path.is_file() and path.suffix.lower() in _ALLOWED_SUFFIXES:
                    docs.append(
                        {
                            "name": path.name,
                            "doc_id": path.stem,
                            "size": path.stat().st_size,
                            "ingested": path.stem in ingested,
                        }
                    )
        return docs

    @router.get("/stats")
    def stats() -> dict:
        cfg = state.settings
        return {
            "count": state.knowledge.count(),
            "documents": len(_documents()),
            "collection": cfg.collection,
            "embedding_model": cfg.embedding_model,
            "chunk_size": cfg.chunk_size,
            "chunk_overlap": cfg.chunk_overlap,
            "top_k": cfg.top_k,
        }

    @router.get("/documents")
    def list_documents() -> dict:
        return {"documents": _documents()}

    @router.post("/upload")
    async def upload(file: UploadFile = File(...)) -> dict:
        filename = Path(file.filename or "").name
        if not filename or Path(filename).suffix.lower() not in _ALLOWED_SUFFIXES:
            raise HTTPException(400, "只支持 .md / .txt / .pdf 文件")

        content = await file.read()
        if len(content) > _MAX_UPLOAD_BYTES:
            raise HTTPException(400, "文件太大（上限 20MB）")
        if not content.strip():
            raise HTTPException(400, "文件内容为空")

        data_dir = Path(state.settings.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / filename
        path.write_bytes(content)

        written = await asyncio.to_thread(state.knowledge.ingest, [path])
        return {"name": filename, "written": written, "count": state.knowledge.count()}

    @router.post("/search")
    async def search(body: SearchBody) -> dict:
        if not body.query.strip():
            raise HTTPException(400, "query 不能为空")
        top_k = body.top_k or state.settings.top_k
        hits = await asyncio.to_thread(state.knowledge.search_with_scores, body.query, top_k)
        return {
            "hits": [
                {
                    "doc_id": hit.chunk.doc_id,
                    "chunk_id": hit.chunk.chunk_id,
                    "file_name": hit.chunk.metadata.get("file_name") or hit.chunk.doc_id,
                    "chunk_index": hit.chunk.metadata.get("chunk_index"),
                    "content": hit.chunk.content,
                    "score": round(hit.score, 4),
                }
                for hit in hits
            ]
        }

    @router.delete("/documents/{name}")
    def delete_document(name: str) -> dict:
        filename = Path(name).name
        path = Path(state.settings.data_dir) / filename
        removed_chunks = state.knowledge.remove_doc(Path(filename).stem)

        deleted_file = False
        if path.exists() and path.is_file():
            path.unlink()
            deleted_file = True

        if not deleted_file and removed_chunks == 0:
            raise HTTPException(404, "文档不存在")
        return {
            "ok": True,
            "name": filename,
            "removed_chunks": removed_chunks,
            "count": state.knowledge.count(),
        }

    @router.post("/reset")
    def reset() -> dict:
        state.knowledge.reset()
        return {"ok": True, "count": state.knowledge.count()}

    return router

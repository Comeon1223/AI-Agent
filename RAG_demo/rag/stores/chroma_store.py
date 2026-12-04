"""Chroma 向量库实现。

要点：
- 向量由外部（BGE）算好传进来，不使用 Chroma 自带的 embedding function，
  这样「谁产生向量」这件事只由 embedding 层决定。
- Chroma 的 metadata 只接受标量，写库前统一做一次降级处理。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import Chunk, SearchHit
from ..registry import registry
from .base import BaseVectorStore


@registry.store("chroma")
class ChromaVectorStore(BaseVectorStore):
    """基于 Chroma 的持久化向量库。"""

    def __init__(
        self,
        persist_dir: str | Path,
        collection_name: str = "rag_demo",
        distance: str = "cosine",
        batch_size: int = 100,
    ) -> None:
        if distance not in {"cosine", "l2", "ip"}:
            raise ValueError("distance 只支持 cosine / l2 / ip")

        import chromadb

        self._persist_dir = Path(persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name
        self._distance = distance
        self._batch_size = batch_size

        self._client = chromadb.PersistentClient(path=str(self._persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": distance},
        )

    # ---------- 写入 ----------
    def add(self, chunks: list[Chunk]) -> int:
        ready = [c for c in chunks if c.embedding is not None]
        if not ready:
            return 0

        written = 0
        for start in range(0, len(ready), self._batch_size):
            batch = ready[start : start + self._batch_size]
            # 用 upsert 而不是 add：同一份文档重复入库时覆盖旧块，而不是抛 id 重复
            self._run(
                lambda b=batch: self._collection.upsert(
                    ids=[c.chunk_id for c in b],
                    embeddings=[c.embedding for c in b],
                    documents=[c.content for c in b],
                    metadatas=[self._sanitize(c) for c in b],
                )
            )
            written += len(batch)
        return written

    # ---------- 检索 ----------
    def search(self, query_vector: list[float], top_k: int) -> list[SearchHit]:
        if top_k <= 0:
            return []

        result = self._run(
            lambda: self._collection.query(
                query_embeddings=[query_vector],
                n_results=top_k,
                include=["documents", "metadatas", "distances"],
            )
        )

        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]

        hits: list[SearchHit] = []
        for chunk_id, content, metadata, distance in zip(ids, documents, metadatas, distances):
            hits.append(
                SearchHit(
                    chunk=Chunk(
                        chunk_id=chunk_id,
                        doc_id=str(metadata.get("doc_id", "")),
                        content=content,
                        metadata=dict(metadata),
                    ),
                    score=self._to_score(float(distance)),
                )
            )
        return hits

    def count(self) -> int:
        # 必须用 lambda：直接传 self._collection.count 会在参数求值时就绑定旧句柄，
        # 重连之后仍然指向已删除的 collection。
        return int(self._run(lambda: self._collection.count()))

    def list_sources(self, limit: int = 1000) -> list[str]:
        result = self._run(
            lambda: self._collection.get(limit=limit, include=["metadatas"])
        )
        names: set[str] = set()
        for metadata in result.get("metadatas") or []:
            source = (metadata or {}).get("source")
            if source:
                names.add(Path(str(source)).name)
        return sorted(names)

    def reset(self) -> None:
        try:
            self._client.delete_collection(self._collection_name)
        except Exception:
            pass  # 可能本来就不存在
        self._reconnect()

    # ---------- 内部 ----------
    def _run(self, action):
        """执行一次库操作；collection 已不存在时重建句柄并重试一次。

        触发场景：界面里点了「清空向量库」，另一个进程（比如 CLI）仍持有
        已被删除的 collection 句柄，访问时报 "collection does not exist"。
        """
        try:
            return action()
        except Exception as exc:
            if not self._is_missing_collection(exc):
                raise
            self._reconnect()
            return action()

    @staticmethod
    def _is_missing_collection(exc: Exception) -> bool:
        text = str(exc).lower()
        return "does not exist" in text or "not found" in text

    def _reconnect(self) -> None:
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": self._distance},
        )

    def _to_score(self, distance: float) -> float:
        """统一成「越大越相似」，方便上层排序和展示。"""
        if self._distance == "cosine":
            return 1.0 - distance
        if self._distance == "ip":
            return -distance
        return 1.0 / (1.0 + distance)

    @staticmethod
    def _sanitize(chunk: Chunk) -> dict[str, Any]:
        metadata: dict[str, Any] = {"doc_id": chunk.doc_id}
        for key, value in chunk.metadata.items():
            if isinstance(value, (str, int, float, bool)):
                metadata[key] = value
            else:
                metadata[key] = str(value)
        return metadata

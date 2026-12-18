"""Chroma 向量库实现。

要点：
- 向量由外部（BGE）算好传进来，不用 Chroma 自带的 embedding function
- metadata 只接受标量，写库前统一降级
- collection 被外部删除后自动重连（自愈）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import VectorStore
from .models import Chunk, SearchHit


class ChromaStore(VectorStore):
    """基于 Chroma 的持久化向量库。"""

    def __init__(
        self,
        persist_dir: str | Path,
        collection: str = "personal_agent",
        distance: str = "cosine",
        batch_size: int = 100,
    ) -> None:
        if distance not in {"cosine", "l2", "ip"}:
            raise ValueError("distance 只支持 cosine / l2 / ip")

        import chromadb

        self._persist_dir = Path(persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection
        self._distance = distance
        self._batch_size = batch_size

        self._client = chromadb.PersistentClient(path=str(self._persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=collection,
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
        return int(self._run(lambda: self._collection.count()))

    def reset(self) -> None:
        try:
            self._client.delete_collection(self._collection_name)
        except Exception:
            pass  # 可能本来就不存在
        self._reconnect()

    def delete_doc(self, doc_id: str) -> int:
        """删掉某篇文档的所有块，返回删除条数。"""
        before = self.count()
        try:
            self._run(lambda: self._collection.delete(where={"doc_id": doc_id}))
        except Exception:
            return 0
        return max(0, before - self.count())

    def list_doc_ids(self) -> list[str]:
        result = self._run(lambda: self._collection.get(include=["metadatas"]))
        ids = {
            str(md.get("doc_id"))
            for md in (result.get("metadatas") or [])
            if md and md.get("doc_id")
        }
        return sorted(ids)

    # ---------- 内部 ----------
    def _run(self, action):
        """执行一次库操作；collection 已不存在时重建句柄并重试一次。"""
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
        """统一成「越大越相似」。"""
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

"""知识库门面：把 loader / splitter / embedding / store 串成一条链路。

上层（Agent）只依赖这个类，不关心内部怎么切分、用哪个向量库。
"""

from __future__ import annotations

from pathlib import Path

from .base import BaseEmbedding, BaseLoader, BaseSplitter, VectorStore
from .models import Chunk, SearchHit
from .rerank import rerank_hits


class KnowledgeBase:
    """知识库：入库 + 检索（向量召回 + 关键词覆盖轻量重排）。"""

    def __init__(
        self,
        loader: BaseLoader,
        splitter: BaseSplitter,
        embedding: BaseEmbedding,
        store: VectorStore,
        *,
        rerank_weight: float = 0.25,
        min_score: float = 0.0,
    ) -> None:
        self._loader = loader
        self._splitter = splitter
        self._embedding = embedding
        self._store = store
        self._rerank_weight = max(0.0, min(1.0, float(rerank_weight)))
        self._min_score = max(0.0, float(min_score))

    @property
    def embedding(self) -> BaseEmbedding:
        """向量模型（长期记忆的语义检索复用同一 embedding）。"""
        return self._embedding

    # ---------- 入库 ----------
    def ingest(self, paths: list[str | Path]) -> int:
        """加载 → 切分 → 向量化 → 写入向量库。返回写入条数。

        同一篇文档重新入库时先清掉它的旧块，避免文档变短后残留陈旧内容。
        """
        documents = []
        for raw in paths:
            documents.extend(self._loader.load(Path(raw)))
        if not documents:
            return 0

        chunks = self._splitter.split(documents)
        if not chunks:
            return 0

        vectors = self._embedding.embed_documents([c.content for c in chunks])
        for chunk, vector in zip(chunks, vectors):
            chunk.embedding = vector

        for doc_id in {c.doc_id for c in chunks}:
            self._store.delete_doc(doc_id)
        return self._store.add(chunks)

    # ---------- 检索 ----------
    def search(self, query: str, top_k: int = 4) -> list[Chunk]:
        """检索最相关的 top_k 个文本块。"""
        return [hit.chunk for hit in self.search_with_scores(query, top_k)]

    def search_with_scores(self, query: str, top_k: int = 4) -> list[SearchHit]:
        """检索并带分数：先向量多召回候选，再用关键词覆盖重排并可选过滤低分。"""
        if top_k <= 0:
            return []
        vector = self._embedding.embed_query(query)
        candidate_k = max(top_k, min(top_k * 3, 20)) if self._rerank_weight > 0 else top_k
        hits = self._store.search(vector, candidate_k)
        if self._rerank_weight > 0:
            hits = rerank_hits(query, hits, weight=self._rerank_weight)
        if self._min_score > 0:
            hits = [hit for hit in hits if hit.score >= self._min_score]
        return hits[:top_k]

    # ---------- 运维 ----------
    def count(self) -> int:
        return self._store.count()

    def reset(self) -> None:
        self._store.reset()

    def remove_doc(self, doc_id: str) -> int:
        """删除某篇文档的全部块。"""
        return self._store.delete_doc(doc_id)

    def list_doc_ids(self) -> list[str]:
        """返回已入库的 doc_id。"""
        return self._store.list_doc_ids()

    def set_splitter(self, splitter: BaseSplitter) -> None:
        """热更新切分参数（只影响之后入库的文档）。"""
        self._splitter = splitter

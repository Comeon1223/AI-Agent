"""RAG 编排层。

只负责把各环节串起来，不关心每个环节具体怎么实现。
换 BGE 换 Chroma 换模型，本文件一行都不用改。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .embeddings.base import BaseEmbedding
from .generators.base import BaseGenerator
from .loaders.base import BaseLoader
from .models import Answer, Document
from .splitters.base import BaseSplitter
from .stores.base import BaseVectorStore


@dataclass(slots=True)
class IngestReport:
    """入库统计，便于排查「为什么没检索到」。"""

    documents: int
    chunks: int
    written: int


class RAGPipeline:
    """检索增强生成流水线。"""

    def __init__(
        self,
        loader: BaseLoader,
        splitter: BaseSplitter,
        embedding: BaseEmbedding,
        store: BaseVectorStore,
        generator: BaseGenerator | None = None,
    ) -> None:
        self._loader = loader
        self._splitter = splitter
        self._embedding = embedding
        self._store = store
        self._generator = generator

    # ---------- 入库 ----------
    def ingest(
        self,
        paths: Iterable[str | Path],
        splitter: BaseSplitter | None = None,
    ) -> IngestReport:
        """入库。

        splitter 可选：界面临时调切分参数时传进来，
        这样不必重建整个 pipeline（重建会让已加载的模型白等一次）。
        """
        documents = self._collect_documents(paths)
        if not documents:
            return IngestReport(documents=0, chunks=0, written=0)

        active_splitter = splitter or self._splitter
        chunks = active_splitter.split(documents)
        if not chunks:
            return IngestReport(documents=len(documents), chunks=0, written=0)

        vectors = self._embedding.embed_documents([c.content for c in chunks])
        for chunk, vector in zip(chunks, vectors):
            chunk.embedding = vector

        written = self._store.add(chunks)
        return IngestReport(documents=len(documents), chunks=len(chunks), written=written)

    # ---------- 查询 ----------
    def query(self, question: str, top_k: int = 4) -> Answer:
        if not question.strip():
            raise ValueError("问题不能为空")

        query_vector = self._embedding.embed_query(question)
        hits = self._store.search(query_vector, top_k)
        answer = self._generator.generate(question, hits) if self._generator else None
        return Answer(question=question, answer=answer, contexts=hits)

    # ---------- 只检索不生成，便于调试召回 ----------
    def retrieve(self, question: str, top_k: int = 4) -> list:
        return self._store.search(self._embedding.embed_query(question), top_k)

    @property
    def size(self) -> int:
        return self._store.count()

    def reset(self) -> None:
        self._store.reset()

    # ---------- 内部 ----------
    def _collect_documents(self, paths: Iterable[str | Path]) -> list[Document]:
        documents: list[Document] = []
        for raw in paths:
            documents.extend(self._loader.load_path(Path(raw)))
        return documents

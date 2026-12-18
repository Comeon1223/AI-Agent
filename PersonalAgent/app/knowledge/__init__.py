"""知识库层。

对外只暴露 `KnowledgeBase` 和 `build_knowledge_base()` 工厂。
具体实现可替换：换 embedding / 向量库 / 切分器，改工厂一处即可。
"""

from __future__ import annotations

from ..config import Settings
from ..config import settings as default_settings
from .base import BaseEmbedding, BaseLoader, BaseSplitter, VectorStore
from .chroma_store import ChromaStore
from .embedding import BGEEmbedding
from .knowledge_base import KnowledgeBase
from .loader import TextLoader
from .models import Chunk, Document, SearchHit
from .splitter import ParagraphSplitter


def build_knowledge_base(settings: Settings | None = None) -> KnowledgeBase:
    """按配置组装知识库。"""
    cfg = settings or default_settings

    loader: BaseLoader = TextLoader()
    splitter: BaseSplitter = ParagraphSplitter(
        chunk_size=cfg.chunk_size, chunk_overlap=cfg.chunk_overlap
    )
    embedding: BaseEmbedding = BGEEmbedding(
        model_name=cfg.embedding_model,
        device=cfg.device,
        hf_endpoint=cfg.hf_endpoint,
        offline=cfg.bge_offline,
    )
    store: VectorStore = ChromaStore(
        persist_dir=cfg.chroma_dir, collection=cfg.collection
    )
    return KnowledgeBase(
        loader=loader,
        splitter=splitter,
        embedding=embedding,
        store=store,
        rerank_weight=cfg.rerank_weight,
        min_score=cfg.retrieve_min_score,
    )


__all__ = [
    "BaseEmbedding",
    "BaseLoader",
    "BaseSplitter",
    "BGEEmbedding",
    "ChromaStore",
    "Chunk",
    "Document",
    "KnowledgeBase",
    "ParagraphSplitter",
    "SearchHit",
    "TextLoader",
    "VectorStore",
    "build_knowledge_base",
]

"""向量库抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Chunk, SearchHit


class BaseVectorStore(ABC):
    """只负责向量的存取与相似度检索，不负责生成向量。"""

    @abstractmethod
    def add(self, chunks: list[Chunk]) -> int:
        """写入一批已带向量的 chunk，返回写入条数。"""

    @abstractmethod
    def search(self, query_vector: list[float], top_k: int) -> list[SearchHit]:
        """按向量检索，返回按相似度降序的结果。"""

    @abstractmethod
    def count(self) -> int:
        """当前库内条数。"""

    @abstractmethod
    def list_sources(self, limit: int = 1000) -> list[str]:
        """已入库的来源文件名列表（去重、排序）。"""

    @abstractmethod
    def reset(self) -> None:
        """清空集合。"""

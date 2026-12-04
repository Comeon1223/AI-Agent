"""切分器抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Chunk, Document


class BaseSplitter(ABC):
    """把 Document 切成若干 Chunk。只负责「切」，不做向量化。"""

    @abstractmethod
    def split(self, documents: list[Document]) -> list[Chunk]:
        """批量切分。"""

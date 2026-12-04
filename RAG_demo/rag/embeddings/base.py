"""向量化抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseEmbedding(ABC):
    """把文本编码成向量。只负责「编码」，不关心存到哪里。"""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """向量维度。"""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """编码文档（入库用），批量。"""

    def embed_query(self, text: str) -> list[float]:
        """编码查询。

        默认与文档走同一套编码；需要「查询指令」的模型可以覆写本方法。
        """
        return self.embed_documents([text])[0]

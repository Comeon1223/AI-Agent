"""知识库层的抽象接口（开闭原则：新增实现不必改这里）。

- BaseLoader    加载文档
- BaseSplitter  把文档切成块
- BaseEmbedding 文本转向量
- VectorStore   向量存储与检索
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from .models import Chunk, Document, SearchHit


class BaseLoader(ABC):
    """文档加载器：路径 → Document 列表。"""

    @abstractmethod
    def load(self, path: Path) -> list[Document]: ...


class BaseSplitter(ABC):
    """切分器：Document 列表 → Chunk 列表。"""

    @abstractmethod
    def split(self, documents: list[Document]) -> list[Chunk]: ...


class BaseEmbedding(ABC):
    """向量化接口：文本 ↔ 向量。"""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]: ...

    @property
    @abstractmethod
    def dimension(self) -> int: ...


class VectorStore(ABC):
    """向量库接口：写入 / 检索 / 清空 / 按文档删除。"""

    @abstractmethod
    def add(self, chunks: list[Chunk]) -> int: ...

    @abstractmethod
    def search(self, query_vector: list[float], top_k: int) -> list[SearchHit]: ...

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def reset(self) -> None: ...

    @abstractmethod
    def delete_doc(self, doc_id: str) -> int:
        """删除某篇文档的全部块，返回删除条数。"""

    @abstractmethod
    def list_doc_ids(self) -> list[str]:
        """返回库里已有的 doc_id 列表。"""

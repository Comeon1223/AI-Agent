"""知识库层的领域对象：Document / Chunk / SearchHit。

只描述数据结构，不含业务逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Document:
    """一整篇原始文档，尚未切分。"""

    doc_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Chunk:
    """切分后的文本块，检索的最小单位。"""

    chunk_id: str
    doc_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    embedding: list[float] | None = None


@dataclass(slots=True)
class SearchHit:
    """一次检索命中的结果：块 + 相似度得分。"""

    chunk: Chunk
    score: float

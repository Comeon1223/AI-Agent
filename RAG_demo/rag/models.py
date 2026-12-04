"""领域数据模型。

只描述数据结构，不包含任何业务逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Document:
    """原始文档：一整篇，尚未切分。"""

    doc_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Chunk:
    """切分后的文本块，是检索的最小单位。"""

    chunk_id: str
    doc_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    embedding: list[float] | None = None


@dataclass(slots=True)
class SearchHit:
    """一次检索命中的结果。"""

    chunk: Chunk
    score: float


@dataclass(slots=True)
class Answer:
    """RAG 的最终输出：答案 + 依据。"""

    question: str
    answer: str | None
    contexts: list[SearchHit]

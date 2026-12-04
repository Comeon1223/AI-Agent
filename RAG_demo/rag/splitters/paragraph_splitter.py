"""段落切分器：优先按空行分段，再按长度聚合，超长段落在句末断开。"""

from __future__ import annotations

import re

from ..models import Chunk, Document
from ..registry import registry
from .base import BaseSplitter

_PARAGRAPH_RE = re.compile(r"\n\s*\n")
_SENTENCE_ENDINGS = "。！？；\n"


@registry.splitter("paragraph")
class ParagraphSplitter(BaseSplitter):
    """保留段落语义的轻量切分。

    - 段落是天然语义边界，先按空行拆
    - 相邻小段合并到 chunk_size 附近，避免碎片太碎
    - 单段超长时退化为定长切分，但尽量切在句末
    - 相邻块之间保留 chunk_overlap 字符，减少边界信息丢失
    """

    def __init__(self, chunk_size: int = 400, chunk_overlap: int = 80) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size 必须为正数")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap 必须 >= 0 且小于 chunk_size")
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def split(self, documents: list[Document]) -> list[Chunk]:
        chunks: list[Chunk] = []
        for doc in documents:
            for index, text in enumerate(self._split_document(doc.content)):
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc.doc_id}::{index:04d}",
                        doc_id=doc.doc_id,
                        content=text,
                        metadata={**doc.metadata, "chunk_index": index},
                    )
                )
        return chunks

    # ---------- 内部实现 ----------
    def _split_document(self, text: str) -> list[str]:
        paragraphs = [p.strip() for p in _PARAGRAPH_RE.split(text) if p.strip()]
        if not paragraphs:
            return []

        pieces: list[str] = []
        for paragraph in paragraphs:
            pieces.extend(self._hard_split(paragraph))

        chunks: list[str] = []
        current = ""
        for piece in pieces:
            candidate = f"{current}\n{piece}" if current else piece
            if len(candidate) <= self._chunk_size:
                current = candidate
                continue

            if current:
                chunks.append(current)
                tail = current[-self._chunk_overlap :] if self._chunk_overlap else ""
                current = f"{tail}\n{piece}".strip() if tail else piece
            else:
                current = piece

        if current:
            chunks.append(current)
        return chunks

    def _hard_split(self, paragraph: str) -> list[str]:
        if len(paragraph) <= self._chunk_size:
            return [paragraph]

        pieces: list[str] = []
        start = 0
        length = len(paragraph)
        while start < length:
            end = min(start + self._chunk_size, length)
            if end < length:
                window = paragraph[start:end]
                cut = max(window.rfind(ch) for ch in _SENTENCE_ENDINGS)
                # 断点太靠前就放弃，避免切出过短的块
                if cut > self._chunk_size * 0.5:
                    end = start + cut + 1
            piece = paragraph[start:end].strip()
            if piece:
                pieces.append(piece)
            start = end
        return pieces

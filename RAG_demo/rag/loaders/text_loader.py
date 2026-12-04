"""纯文本 / Markdown 加载器。"""

from __future__ import annotations

from pathlib import Path

from ..models import Document
from ..registry import registry
from .base import BaseLoader


@registry.loader("text")
class TextFileLoader(BaseLoader):
    """读取 .txt / .md，整篇作为一条 Document。"""

    def __init__(self, encoding: str = "utf-8") -> None:
        self._encoding = encoding
        self._suffixes = {".txt", ".md", ".markdown"}

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self._suffixes

    def load(self, path: Path) -> list[Document]:
        text = path.read_text(encoding=self._encoding)
        if not text.strip():
            return []
        return [
            Document(
                doc_id=path.stem,
                content=text,
                metadata={"source": str(path), "suffix": path.suffix.lower()},
            )
        ]

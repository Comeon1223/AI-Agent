"""文档加载器：把文件读成 Document。

只负责「读」，不负责切分。
"""

from __future__ import annotations

from pathlib import Path

from .base import BaseLoader
from .models import Document

_TEXT_SUFFIXES = {".md", ".markdown", ".txt"}


class TextLoader(BaseLoader):
    """文本类文件加载器（.md / .txt / .pdf）。"""

    def load(self, path: Path) -> list[Document]:
        path = Path(path)
        if path.is_dir():
            documents: list[Document] = []
            for child in sorted(path.iterdir()):
                if child.is_file() and self._accepts(child):
                    documents.extend(self.load(child))
            return documents

        if not path.is_file() or not self._accepts(path):
            return []

        suffix = path.suffix.lower()
        if suffix == ".pdf":
            content = self._read_pdf(path)
        else:
            content = path.read_text(encoding="utf-8", errors="ignore")

        content = content.strip()
        if not content:
            return []
        return [
            Document(
                doc_id=path.stem,
                content=content,
                metadata={"source": str(path), "suffix": suffix, "file_name": path.name},
            )
        ]

    @staticmethod
    def _accepts(path: Path) -> bool:
        return path.suffix.lower() in _TEXT_SUFFIXES or path.suffix.lower() == ".pdf"

    @staticmethod
    def _read_pdf(path: Path) -> str:
        try:
            from pypdf import PdfReader
        except ImportError:  # 没有 pypdf 就跳过 PDF
            return ""
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(f"[第 {index} 页]\n{text}")
        return "\n\n".join(pages)

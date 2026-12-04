"""PDF 加载器。

两个容易踩的坑，这里都处理了：
1. PDF 里常用「康熙部首」字形表示普通汉字（如 ⽉ 而非 月），
   直接入库会导致检索匹配不上，必须做 NFKC 规范化。
2. 中文 PDF 的排版换行会把一句话拆成多行，需要合并，
   否则切分器按空行分段时会切出一堆碎片。
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from ..models import Document
from ..registry import registry
from .base import BaseLoader

# 中文/字母后紧跟换行再接中文，说明是排版换行，不是段落边界
_SOFT_WRAP_RE = re.compile(r"(?<=[\u4e00-\u9fff，、；：）】])\n(?=[\u4e00-\u9fff])")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_SPACES_RE = re.compile(r"[ \t]{2,}")


@registry.loader("pdf")
class PdfFileLoader(BaseLoader):
    """按页提取 PDF 文本，整篇作为一条 Document。"""

    def __init__(self, keep_page_marker: bool = True) -> None:
        self._suffixes = {".pdf"}
        self._keep_page_marker = keep_page_marker

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self._suffixes

    def load(self, path: Path) -> list[Document]:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception as exc:
                raise ValueError(f"PDF 已加密，无法读取: {path.name}") from exc

        pages: list[str] = []
        for index, page in enumerate(reader.pages, start=1):
            text = self._clean(page.extract_text() or "")
            if not text:
                continue
            pages.append(f"[第 {index} 页]\n{text}" if self._keep_page_marker else text)

        if not pages:
            raise ValueError(
                f"{path.name} 没有可提取的文本层，可能是扫描件，需要先做 OCR"
            )

        return [
            Document(
                doc_id=path.stem,
                content="\n\n".join(pages),
                metadata={
                    "source": str(path),
                    "suffix": path.suffix.lower(),
                    "page_count": len(reader.pages),
                },
            )
        ]

    @staticmethod
    def _clean(text: str) -> str:
        # NFKC：把康熙部首（⽉→月）、全角字母数字等统一成常规字符
        text = unicodedata.normalize("NFKC", text)
        text = text.replace("\u00a0", " ")
        text = _SOFT_WRAP_RE.sub("", text)      # 合并段内换行
        text = _SPACES_RE.sub(" ", text)         # 压缩连续空格
        text = _MULTI_BLANK_RE.sub("\n\n", text)  # 压缩连续空行
        return text.strip()

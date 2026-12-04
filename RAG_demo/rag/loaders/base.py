"""加载器抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import Document


class BaseLoader(ABC):
    """把磁盘上的文件读成 Document。只负责「读」，不负责切分和向量化。"""

    @abstractmethod
    def supports(self, path: Path) -> bool:
        """是否支持该文件类型。"""

    @abstractmethod
    def load(self, path: Path) -> list[Document]:
        """读取单个文件，返回若干 Document。"""

    def load_path(self, path: Path) -> list[Document]:
        """读取一个路径：文件直接读，目录则递归读取所有受支持的子文件。

        放在基类里，避免调用方各自重复实现「目录还是文件」的判断。
        """
        path = Path(path)
        if path.is_dir():
            documents: list[Document] = []
            for file in sorted(path.rglob("*")):
                if file.is_file() and self.supports(file):
                    documents.extend(self.load(file))
            return documents

        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {path}")
        if not self.supports(path):
            return []
        return self.load(path)

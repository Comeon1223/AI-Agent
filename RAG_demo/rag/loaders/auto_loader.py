"""组合加载器：按文件后缀自动委派给具体的加载器。

存在的意义是让「支持新格式」这件事不需要改调用方：
新增一个 loader 并注册后，本类自动把它纳入分发行列，
pipeline / service 里写的是 loader="auto"，一行都不用动。
"""

from __future__ import annotations

from pathlib import Path

from ..models import Document
from ..registry import registry
from .base import BaseLoader


@registry.loader("auto")
class AutoLoader(BaseLoader):
    """把读取请求分发到能处理该后缀的加载器。"""

    def __init__(self) -> None:
        # 排除自己，避免递归
        self._loaders: list[BaseLoader] = registry.create_all_loaders(exclude={"auto"})

    @property
    def supported_suffixes(self) -> list[str]:
        suffixes: set[str] = set()
        for loader in self._loaders:
            # 具体加载器把后缀放在 _suffixes 里，这里只做展示用途
            suffixes.update(getattr(loader, "_suffixes", set()))
        return sorted(suffixes)

    def supports(self, path: Path) -> bool:
        return any(loader.supports(path) for loader in self._loaders)

    def load(self, path: Path) -> list[Document]:
        path = Path(path)
        for loader in self._loaders:
            if loader.supports(path):
                return loader.load(path)
        return []

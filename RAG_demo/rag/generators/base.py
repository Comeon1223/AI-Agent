"""生成器抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import SearchHit


class BaseGenerator(ABC):
    """基于检索到的上下文回答问题。只负责「生成」，不负责检索。"""

    @abstractmethod
    def generate(self, question: str, contexts: list[SearchHit]) -> str:
        """给定问题和参考资料，返回答案文本。"""

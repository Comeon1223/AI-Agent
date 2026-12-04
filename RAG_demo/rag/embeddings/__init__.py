"""向量化子包。导入实现以触发注册。"""

from .base import BaseEmbedding
from .bge import BGEEmbedding

__all__ = ["BaseEmbedding", "BGEEmbedding"]

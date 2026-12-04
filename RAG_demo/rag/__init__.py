"""RAG demo 包入口。

导入各实现子包，触发注册中心的自动登记；
registry 里没有这些 import 的话，工厂就找不到组件。
"""

from .models import Answer, Chunk, Document, SearchHit
from .pipeline import IngestReport, RAGPipeline
from .registry import ComponentRegistry, registry

# 以下导入只为触发装饰器注册，不要删
from .loaders import AutoLoader, BaseLoader, PdfFileLoader, TextFileLoader
from .splitters import BaseSplitter, ParagraphSplitter
from .embeddings import BaseEmbedding, BGEEmbedding
from .stores import BaseVectorStore, ChromaVectorStore
from .generators import BaseGenerator, OpenAICompatibleGenerator

__all__ = [
    "Answer",
    "Chunk",
    "Document",
    "SearchHit",
    "IngestReport",
    "RAGPipeline",
    "ComponentRegistry",
    "registry",
    "BaseLoader",
    "TextFileLoader",
    "PdfFileLoader",
    "AutoLoader",
    "BaseSplitter",
    "ParagraphSplitter",
    "BaseEmbedding",
    "BGEEmbedding",
    "BaseVectorStore",
    "ChromaVectorStore",
    "BaseGenerator",
    "OpenAICompatibleGenerator",
]

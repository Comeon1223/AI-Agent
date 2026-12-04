"""应用服务层：把 RAG 组件组装成界面可直接调用的服务。

职责边界：
- 持有当前配置
- 按配置构建 pipeline，并对「加载很慢的向量模型」做缓存
- 提供上传、切分预览、入库、问答、统计、清库

不包含任何界面代码；界面只负责调用这里的方法。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

import config
from rag import RAGPipeline, registry
from rag.models import Answer, Chunk


@dataclass
class AppSettings:
    """界面可调的全部参数。"""

    # 向量化
    embedding_model: str = config.BGE_MODEL_NAME
    device: str = config.BGE_DEVICE
    # 向量库
    collection: str = config.CHROMA_COLLECTION
    distance: str = config.CHROMA_DISTANCE
    # 切分
    chunk_size: int = config.CHUNK_SIZE
    chunk_overlap: int = config.CHUNK_OVERLAP
    # 检索
    top_k: int = config.TOP_K
    # 生成
    llm_base_url: str = config.LLM_BASE_URL
    llm_model: str = config.LLM_MODEL
    llm_api_key: str = config.LLM_API_KEY or ""
    llm_temperature: float = config.LLM_TEMPERATURE


@dataclass
class LibraryStats:
    """知识库现状，用于界面展示。"""

    total_chunks: int
    total_sources: int
    sources: list[str] = field(default_factory=list)


class RAGService:
    """界面与 RAG 内核之间的唯一通道。"""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._settings = settings or AppSettings()
        self._lock = threading.RLock()
        self._pipeline: RAGPipeline | None = None
        # 模型加载要好几秒，单独缓存；只改切分参数时不必重载
        self._embedding = None
        self._embedding_key: tuple[str, str] | None = None
        self._store = None
        self._store_key: tuple[str, str, str] | None = None

    # ---------- 配置 ----------
    @property
    def settings(self) -> AppSettings:
        return self._settings

    def update_settings(self, **changes) -> AppSettings:
        """更新配置并让 pipeline 失效。

        向量模型或向量库参数变化会导致已有向量不可用，
        返回值里的 needs_rebuild 由调用方提示用户重建库。
        """
        with self._lock:
            self._settings = replace(self._settings, **changes)
            self._pipeline = None
            return self._settings

    def needs_rebuild(self, old: AppSettings, new: AppSettings) -> bool:
        """哪些改动会让已有向量失效。"""
        return (
            old.embedding_model != new.embedding_model
            or old.collection != new.collection
            or old.distance != new.distance
        )

    # ---------- 组件装配 ----------
    def _get_embedding(self):
        key = (self._settings.embedding_model, self._settings.device)
        if self._embedding is None or self._embedding_key != key:
            self._embedding = registry.create_embedding(
                "bge",
                model_name=self._settings.embedding_model,
                device=self._settings.device,
                batch_size=config.BGE_BATCH_SIZE,
                offline=config.BGE_OFFLINE,
            )
            self._embedding_key = key
        return self._embedding

    def _get_store(self):
        key = (
            self._settings.collection,
            self._settings.distance,
            str(config.CHROMA_PERSIST_DIR),
        )
        if self._store is None or self._store_key != key:
            self._store = registry.create_store(
                "chroma",
                persist_dir=config.CHROMA_PERSIST_DIR,
                collection_name=self._settings.collection,
                distance=self._settings.distance,
            )
            self._store_key = key
        return self._store

    def _get_pipeline(self) -> RAGPipeline:
        with self._lock:
            if self._pipeline is None:
                splitter = registry.create_splitter(
                    "paragraph",
                    chunk_size=self._settings.chunk_size,
                    chunk_overlap=self._settings.chunk_overlap,
                )
                generator = None
                if self._settings.llm_api_key:
                    generator = registry.create_generator(
                        "openai_compatible",
                        api_key=self._settings.llm_api_key,
                        base_url=self._settings.llm_base_url,
                        model=self._settings.llm_model,
                        temperature=self._settings.llm_temperature,
                    )
                self._pipeline = RAGPipeline(
                    loader=registry.create_loader("auto"),
                    splitter=splitter,
                    embedding=self._get_embedding(),
                    store=self._get_store(),
                    generator=generator,
                )
            return self._pipeline

    # ---------- 知识库操作 ----------
    def load_documents(self, paths: Iterable[str | Path]):
        loader = registry.create_loader("auto")
        documents = []
        for raw in paths:
            documents.extend(loader.load_path(Path(raw)))
        return documents

    def preview_split(
        self, paths: Iterable[str | Path], chunk_size: int, chunk_overlap: int
    ) -> list[Chunk]:
        """只切分不入库，快速预览效果（不加载向量模型）。"""
        documents = self.load_documents(paths)
        if not documents:
            return []
        splitter = registry.create_splitter(
            "paragraph", chunk_size=chunk_size, chunk_overlap=chunk_overlap
        )
        return splitter.split(documents)

    def ingest(
        self,
        paths: Iterable[str | Path],
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ):
        """切分并写入向量库。

        切分参数直接从界面传入，不改全局配置，
        这样 pipeline（含已加载的模型）不会被销毁重建。
        """
        with self._lock:
            pipeline = self._get_pipeline()
            splitter = None
            if chunk_size is not None and chunk_overlap is not None:
                splitter = registry.create_splitter(
                    "paragraph",
                    chunk_size=int(chunk_size),
                    chunk_overlap=int(chunk_overlap),
                )
            return pipeline.ingest(list(paths), splitter=splitter)

    def warmup(self) -> float:
        """预加载向量模型与向量库，避免第一次提问卡十几秒。

        返回耗时秒数，供界面显示。
        """
        import time

        start = time.perf_counter()
        with self._lock:
            self._get_embedding()
            self._get_store()
        return time.perf_counter() - start

    def chat(self, question: str) -> Answer:
        # 只在获取 pipeline 时短暂加锁；查询本身不持锁。
        # 否则一次慢请求会把「清空向量库」「入库」等操作全部堵住。
        pipeline = self._get_pipeline()
        return pipeline.query(question, top_k=self._settings.top_k)

    def stats(self) -> LibraryStats:
        store = self._get_store()
        total = store.count()
        sources = store.list_sources() if total else []
        return LibraryStats(total_chunks=total, total_sources=len(sources), sources=sources)

    def reset(self) -> None:
        with self._lock:
            self._get_store().reset()

"""BGE 向量模型封装（sentence-transformers）。

中文检索细节：
- 文档入库直接编码，不加前缀
- 查询时加一句中文指令（BGE 推荐），让 query 和 document 落在同一语义空间
"""

from __future__ import annotations

import os

from .base import BaseEmbedding

DEFAULT_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："


class BGEEmbedding(BaseEmbedding):
    """BAAI/bge-*-zh-v1.5 系列。"""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-zh-v1.5",
        device: str = "cpu",
        normalize: bool = True,
        batch_size: int = 16,
        query_instruction: str = DEFAULT_QUERY_INSTRUCTION,
        hf_endpoint: str | None = "https://hf-mirror.com",
        offline: bool = True,
    ) -> None:
        if hf_endpoint:
            os.environ.setdefault("HF_ENDPOINT", hf_endpoint)
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

        from sentence_transformers import SentenceTransformer

        self._model_name = model_name
        self._model = self._load(SentenceTransformer, model_name, device, offline)
        self._normalize = normalize
        self._batch_size = batch_size
        self._query_instruction = query_instruction
        self._dimension = self._read_dimension()

    @staticmethod
    def _load(sentence_transformer, model_name: str, device: str, offline: bool):
        """优先本地缓存离线加载，避免联网解析 revision（镜像 502 会卡几十秒）。"""
        if offline:
            try:
                return sentence_transformer(model_name, device=device, local_files_only=True)
            except Exception:
                pass  # 本地没有缓存，回退联网下载
        return sentence_transformer(model_name, device=device)

    def _read_dimension(self) -> int:
        reader = getattr(self._model, "get_embedding_dimension", None) or getattr(
            self._model, "get_sentence_embedding_dimension"
        )
        return int(reader())

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.encode(
            texts,
            batch_size=self._batch_size,
            normalize_embeddings=self._normalize,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        # 查询侧加指令；文档侧不加
        return self.embed_documents([f"{self._query_instruction}{text}"])[0]

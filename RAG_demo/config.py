"""集中配置。

所有可调参数都在这里，业务代码不出现魔法数字。
"""

from __future__ import annotations

import os
from pathlib import Path

# 国内直连 huggingface.co 拉 BGE 模型经常超时，默认走镜像。
# 必须在导入 sentence-transformers 之前设置，所以放在模块顶部。
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STORAGE_DIR = BASE_DIR / "storage"


def _load_env_file(path: Path) -> None:
    """极简 .env 解析，避免为读几个变量再引一个依赖。"""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env_file(BASE_DIR / ".env")

# ---------- 文档切分 ----------
CHUNK_SIZE = 400
CHUNK_OVERLAP = 80

# ---------- 向量化（BGE） ----------
EMBEDDING_PROVIDER = "bge"
BGE_MODEL_NAME = os.environ.get("RAG_BGE_MODEL", "BAAI/bge-small-zh-v1.5")
BGE_DEVICE = os.environ.get("RAG_BGE_DEVICE", "cpu")
BGE_BATCH_SIZE = 16
# 本地已有模型缓存时优先离线加载，避免每次联网解析版本（镜像 502 会卡几十秒）。
# 要下载新模型时设环境变量 RAG_BGE_OFFLINE=0。
BGE_OFFLINE = os.environ.get("RAG_BGE_OFFLINE", "1") != "0"

# ---------- 向量库（Chroma） ----------
STORE_PROVIDER = "chroma"    
CHROMA_PERSIST_DIR = STORAGE_DIR / "chroma" #向量库目录
CHROMA_COLLECTION = "rag_demo"  #集合名
CHROMA_DISTANCE = "cosine"  #余弦相似度

# ---------- 检索 ----------
TOP_K = 4

# ---------- 生成（可选，没配 key 就只做检索） ----------
LLM_API_KEY = (
    os.environ.get("RAG_LLM_API_KEY")
    or os.environ.get("DEEPSEEK_API_KEY")
    or os.environ.get("OPENAI_API_KEY")
)
LLM_BASE_URL = os.environ.get("RAG_LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_MODEL = os.environ.get("RAG_LLM_MODEL", "deepseek-chat")
LLM_TEMPERATURE = 0.2

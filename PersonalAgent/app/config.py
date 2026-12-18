"""配置：只从环境变量读，集中一处，别处不 import os 读配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# 读取项目根的 .env（不覆盖既有环境变量）
load_dotenv(ROOT / ".env", override=False)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def _env_path(key: str, default: Path) -> Path:
    """读一个目录配置：空 = default；相对路径相对项目根。"""
    raw = _env(key, "").strip()
    if not raw:
        return default
    path = Path(raw).expanduser()
    return path if path.is_absolute() else ROOT / path


@dataclass(frozen=True)
class Settings:
    """全局配置。意图是只读快照，用 dataclass(frozen=True) 防改。"""

    # ---- 模型 ----
    llm_api_key: str = field(default_factory=lambda: _env("RAG_LLM_API_KEY"))
    llm_base_url: str = field(default_factory=lambda: _env("RAG_LLM_BASE_URL", "https://api.deepseek.com"))
    llm_model: str = field(default_factory=lambda: _env("RAG_LLM_MODEL", "deepseek-chat"))

    # ---- 知识库 ----
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    chroma_dir: Path = field(default_factory=lambda: ROOT / "storage" / "chroma")
    collection: str = field(default_factory=lambda: _env("PA_COLLECTION", "personal_agent"))
    embedding_model: str = field(default_factory=lambda: _env("PA_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"))
    device: str = field(default_factory=lambda: _env("PA_DEVICE", "cpu"))
    # 离线加载 embedding（本地有缓存时不再联网查 revision）
    bge_offline: bool = field(default_factory=lambda: _env("PA_BGE_OFFLINE", "1") != "0")
    hf_endpoint: str = field(default_factory=lambda: _env("HF_ENDPOINT", "https://hf-mirror.com"))

    # ---- 切分 ----
    chunk_size: int = field(default_factory=lambda: int(_env("PA_CHUNK_SIZE", "400")))
    chunk_overlap: int = field(default_factory=lambda: int(_env("PA_CHUNK_OVERLAP", "80")))
    top_k: int = field(default_factory=lambda: int(_env("PA_TOP_K", "4")))
    # 检索重排：0 = 关闭；权重为关键词覆盖分占比，min_score 为过滤阈值（0 = 不过滤）
    rerank_weight: float = field(
        default_factory=lambda: float(_env("PA_RERANK_WEIGHT", "0.25"))
    )
    retrieve_min_score: float = field(
        default_factory=lambda: float(_env("PA_RETRIEVE_MIN_SCORE", "0"))
    )

    # ---- 内置文件操作工具（LangChain FileManagementToolkit 的沙箱根目录）----
    file_root: Path = field(default_factory=lambda: _env_path("PA_FILE_ROOT", ROOT / "workspace"))

    # ---- MCP ----
    mcp_transport: str = field(default_factory=lambda: _env("PA_MCP_TRANSPORT", "stdio"))
    mcp_stdio_command: str = field(default_factory=lambda: _env("PA_MCP_STDIO_COMMAND", ""))
    mcp_sse_url: str = field(default_factory=lambda: _env("PA_MCP_SSE_URL", ""))
    mcp_http_url: str = field(default_factory=lambda: _env("PA_MCP_HTTP_URL", ""))

    # ---- 记忆（会话摘要 + 长期记忆）----
    memory_enabled: bool = field(default_factory=lambda: _env("PA_MEMORY_ENABLED", "1") != "0")
    memory_top_k: int = field(default_factory=lambda: int(_env("PA_MEMORY_TOP_K", "4")))
    memory_min_score: float = field(default_factory=lambda: float(_env("PA_MEMORY_MIN_SCORE", "0.35")))
    memory_history_turns: int = field(default_factory=lambda: int(_env("PA_MEMORY_HISTORY_TURNS", "4")))
    memory_summary_chars: int = field(default_factory=lambda: int(_env("PA_MEMORY_SUMMARY_CHARS", "600")))
    memory_auto_extract: bool = field(default_factory=lambda: _env("PA_MEMORY_AUTO_EXTRACT", "1") != "0")

    # ---- 护栏 / 日志 ----
    # 单次请求预算（0 = 关闭）：防止异常上下文/工具循环一次请求消耗失控
    max_tokens_per_request: int = field(
        default_factory=lambda: int(_env("PA_MAX_TOKENS_PER_REQUEST", "120000"))
    )
    max_model_calls_per_request: int = field(
        default_factory=lambda: int(_env("PA_MAX_MODEL_CALLS_PER_REQUEST", "40"))
    )
    log_level: str = field(default_factory=lambda: _env("PA_LOG_LEVEL", "INFO"))

    # ---- 服务 ----
    host: str = field(default_factory=lambda: _env("PA_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(_env("PA_PORT", "8000")))


# 全局单例：模块导入时只建一次
settings = Settings()


ENV_FILE = ROOT / ".env"


def save_env(updates: dict[str, str]) -> None:
    """把若干键值写回 .env（保留原有的行与注释，同名键就地替换，没有就追加）。"""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    seen: set[str] = set()
    out: list[str] = []

    for line in lines:
        stripped = line.strip()
        matched = False
        for key, value in updates.items():
            if stripped.startswith(f"{key}="):
                out.append(f"{key}={value}")
                seen.add(key)
                matched = True
                break
        if not matched:
            out.append(line)

    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}={value}")

    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_FILE, 0o600)  # 密钥文件仅当前用户可读写（尽力而为）
    except OSError:
        pass
    for key, value in updates.items():
        os.environ[key] = value

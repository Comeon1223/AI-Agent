"""配置管理 API：读取（脱敏）/ 更新（写回 .env + 热生效）。"""

from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..config import ENV_FILE, save_env
from ..knowledge import ParagraphSplitter
from ..tools import make_knowledge_search_tool
from .state import AppState, refresh_agents

# (API 字段名, Settings 字段名, .env 键名)
_LLM_FIELDS = (
    ("base_url", "llm_base_url", "RAG_LLM_BASE_URL"),
    ("model", "llm_model", "RAG_LLM_MODEL"),
    ("api_key", "llm_api_key", "RAG_LLM_API_KEY"),
)
_KNOWLEDGE_FIELDS = (
    ("top_k", "top_k", "PA_TOP_K"),
    ("chunk_size", "chunk_size", "PA_CHUNK_SIZE"),
    ("chunk_overlap", "chunk_overlap", "PA_CHUNK_OVERLAP"),
)
_MCP_FIELDS = (
    ("transport", "mcp_transport", "PA_MCP_TRANSPORT"),
    ("stdio_command", "mcp_stdio_command", "PA_MCP_STDIO_COMMAND"),
    ("sse_url", "mcp_sse_url", "PA_MCP_SSE_URL"),
    ("http_url", "mcp_http_url", "PA_MCP_HTTP_URL"),
)
_VALID_MCP_TRANSPORTS = {"", "stdio", "sse", "streamable_http", "streamable-http", "http"}


class LLMConfig(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None  # 留空 = 不修改


class KnowledgeConfig(BaseModel):
    top_k: int | None = None
    chunk_size: int | None = None
    chunk_overlap: int | None = None


class MCPConfig(BaseModel):
    transport: str | None = None
    stdio_command: str | None = None
    sse_url: str | None = None
    http_url: str | None = None


class ConfigUpdate(BaseModel):
    llm: LLMConfig | None = None
    knowledge: KnowledgeConfig | None = None
    mcp: MCPConfig | None = None


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}{'*' * 6}{key[-4:]}"


def serialize_config(state: AppState) -> dict:
    cfg = state.settings
    return {
        "llm": {
            "base_url": cfg.llm_base_url,
            "model": cfg.llm_model,
            "api_key_set": bool(cfg.llm_api_key),
            "api_key_masked": _mask(cfg.llm_api_key),
        },
        "knowledge": {
            "collection": cfg.collection,
            "embedding_model": cfg.embedding_model,
            "chunk_size": cfg.chunk_size,
            "chunk_overlap": cfg.chunk_overlap,
            "top_k": cfg.top_k,
        },
        "mcp": {
            "transport": cfg.mcp_transport,
            "stdio_command": cfg.mcp_stdio_command,
            "sse_url": cfg.mcp_sse_url,
            "http_url": cfg.mcp_http_url,
        },
        "server": {"host": cfg.host, "port": cfg.port},
        "env_file": str(ENV_FILE),
    }


def build_config_router(state: AppState) -> APIRouter:
    router = APIRouter(prefix="/api/config", tags=["config"])

    @router.get("")
    def get_config() -> dict:
        return serialize_config(state)

    @router.put("")
    def update_config(body: ConfigUpdate) -> dict:
        changes: dict[str, object] = {}
        env: dict[str, str] = {}

        # ---- LLM ----
        if body.llm is not None:
            payload = body.llm.model_dump()
            for api_field, field_name, env_key in _LLM_FIELDS:
                value = payload.get(api_field)
                if value is None:
                    continue
                value = value.strip()
                if not value:  # api_key 留空表示不改；其它字段也不接受空
                    continue
                changes[field_name] = value
                env[env_key] = value

        # ---- 知识库 ----
        if body.knowledge is not None:
            payload = body.knowledge.model_dump()
            for api_field, field_name, env_key in _KNOWLEDGE_FIELDS:
                value = payload.get(api_field)
                if value is None:
                    continue
                changes[field_name] = int(value)
                env[env_key] = str(value)

            new_size = int(changes.get("chunk_size", state.settings.chunk_size))
            new_overlap = int(changes.get("chunk_overlap", state.settings.chunk_overlap))
            if new_size <= 0:
                raise HTTPException(400, "chunk_size 必须 > 0")
            if new_overlap < 0 or new_overlap >= new_size:
                raise HTTPException(400, "chunk_overlap 必须 >= 0 且小于 chunk_size")
            top_k = int(changes.get("top_k", state.settings.top_k))
            if top_k < 1:
                raise HTTPException(400, "top_k 必须 >= 1")

        # ---- MCP ----
        if body.mcp is not None:
            payload = body.mcp.model_dump()
            for api_field, field_name, env_key in _MCP_FIELDS:
                value = payload.get(api_field)
                if value is None:
                    continue
                value = value.strip()
                if api_field == "transport":
                    value = value.lower()
                    if value not in _VALID_MCP_TRANSPORTS:
                        raise HTTPException(400, "transport 只支持 stdio / sse / streamable_http（或留空）")
                changes[field_name] = value
                env[env_key] = value

        if not changes:
            return {"ok": True, "applied": False, "config": serialize_config(state)}

        state.settings = replace(state.settings, **changes)
        save_env(env)

        cfg = state.settings
        # 切分器热更新（只影响之后入库的文档）
        state.knowledge.set_splitter(
            ParagraphSplitter(chunk_size=cfg.chunk_size, chunk_overlap=cfg.chunk_overlap)
        )
        # 知识库检索 top_k 可能变了 → 重新注册知识库工具
        state.registry.register(make_knowledge_search_tool(state.knowledge, top_k=cfg.top_k), source="knowledge")
        # 模型 / top_k 变了 → 重建两类 Agent
        refresh_agents(state)

        return {"ok": True, "applied": True, "config": serialize_config(state)}

    return router

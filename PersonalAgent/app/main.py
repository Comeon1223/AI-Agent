"""入口：组装依赖 + 启动 FastAPI 服务。

用法：
    python -m app.main serve            # 启动 HTTP 服务
    python -m app.main ingest [path]    # 文档入库
    python -m app.main ask "问题"       # 命令行提问
"""

from __future__ import annotations

import argparse
from typing import Any

from fastapi import FastAPI

from .api.app import create_app
from .api.state import AppState, refresh_agents
from .config import ROOT, Settings
from .config import settings as default_settings
from .models import Complexity, UserRequest
from .routing import AgentRouter
from .tools import ToolRegistry, make_knowledge_search_tool
from .tools.custom import CustomToolStore, make_http_tool


def build_runtime(cfg: Settings | None = None) -> AppState:
    """组装所有依赖：知识库 → 工具注册表 → Agent（简单 + 多智能体工作流）→ Router。"""
    from .knowledge import build_knowledge_base
    from .sessions import SessionStore
    from .tools.file_tools import make_file_tools
    from .tools.mcp_manager import MCPManager
    from .tools.mcp_servers import MCPServerStore
    from .tools.web import make_web_tools
    from .workflows import WorkflowStore

    cfg = cfg or default_settings
    knowledge = build_knowledge_base(cfg)

    registry = ToolRegistry()
    registry.register(make_knowledge_search_tool(knowledge, top_k=cfg.top_k), source="knowledge")

    # 内置联网工具（无需 API Key：Bing 结果解析 + 网页正文提取）
    for tool in make_web_tools():
        registry.register(tool, source="builtin")

    # 内置文件操作工具（LangChain FileManagementToolkit，限制在沙箱目录 cfg.file_root 内）
    for tool in make_file_tools(cfg.file_root):
        registry.register(tool, source="builtin")

    # 自定义工具（上次保存的）→ 重新包装注册
    custom_store = CustomToolStore(ROOT / "storage" / "custom_tools.json")
    for spec in custom_store.load():
        try:
            registry.register(make_http_tool(spec), source="custom")
        except Exception:
            pass  # 单条配置坏掉不影响启动

    # 多智能体工作流库（首次启动从旧 workflow.json 迁移，并附带小说示例）
    workflow_store = WorkflowStore(
        ROOT / "storage" / "workflows.json", legacy_path=ROOT / "storage" / "workflow.json"
    )

    # 对话会话持久化（storage/sessions/<id>.json）
    session_store = SessionStore(ROOT / "storage" / "sessions")

    # 记忆：会话滚动摘要 + 长期记忆（storage/memory.json + 向量缓存）
    from .agents.model_factory import build_model
    from .memory import MemoryService, MemoryStore

    memory_store = MemoryStore(ROOT / "storage" / "memory.json")
    memory_service = MemoryService(
        session_store=session_store,
        memory_store=memory_store,
        embedder=knowledge.embedding,
        settings=cfg,
        model_builder=lambda: build_model(cfg),
    )

    # 多 MCP 服务配置（首次从旧 .env 的 PA_MCP_* 迁移；运行时连接由 MCPManager 管理）
    mcp_store = MCPServerStore(ROOT / "storage" / "mcp_servers.json", legacy=cfg)
    mcp_manager = MCPManager(mcp_store, registry)

    state = AppState(
        router=AgentRouter(),
        knowledge=knowledge,
        registry=registry,
        settings=cfg,
        custom_store=custom_store,
        workflow_store=workflow_store,
        session_store=session_store,
        memory_service=memory_service,
        mcp_manager=mcp_manager,
    )
    refresh_agents(state)
    return state


def build_router(cfg: Settings | None = None) -> tuple[AgentRouter, Any]:
    """兼容旧接口（只返回 router 和 knowledge）。"""
    runtime = build_runtime(cfg)
    return runtime.router, runtime.knowledge


def build_app(cfg: Settings | None = None) -> FastAPI:
    """供 uvicorn 工厂模式使用（推荐：uvicorn app.main:build_app --factory）。"""
    return create_app(build_runtime(cfg))


def main() -> None:
    parser = argparse.ArgumentParser(description="PersonalAgent")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="启动 HTTP 服务")
    p_ingest = sub.add_parser("ingest", help="把文档加入知识库")
    p_ingest.add_argument("path", nargs="?", default=str(default_settings.data_dir))
    p_ask = sub.add_parser("ask", help="命令行提问")
    p_ask.add_argument("question")
    p_ask.add_argument("--session", default="cli")

    args = parser.parse_args()
    cmd = args.command or "serve"

    if cmd == "serve":
        import uvicorn

        uvicorn.run(build_app(), host=default_settings.host, port=default_settings.port)
        return

    if cmd == "ingest":
        from .knowledge import build_knowledge_base

        knowledge = build_knowledge_base(default_settings)
        written = knowledge.ingest([args.path])
        print(f"入库完成：写入 {written} 条，库内共 {knowledge.count()} 条")
        return

    if cmd == "ask":
        runtime = build_runtime()
        request = UserRequest(content=args.question, session_id=args.session)
        agent = runtime.router.route(request)
        result = agent.invoke(request)
        print(result.answer)
        if result.sources:
            print("来源：" + "、".join(result.sources))
        return


if __name__ == "__main__":
    main()

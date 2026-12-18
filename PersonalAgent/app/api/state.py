"""应用运行时状态：路由、知识库、工具注册表、配置等共享对象。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..config import Settings

_logger = logging.getLogger(__name__)
from ..knowledge import KnowledgeBase
from ..memory import MemoryService
from ..routing import AgentRouter
from ..sessions.store import SessionStore
from ..tools.custom import CustomToolStore
from ..tools.mcp_manager import MCPManager
from ..tools.registry import ToolRegistry
from ..workflows.store import WorkflowStore


@dataclass
class AppState:
    router: AgentRouter
    knowledge: KnowledgeBase
    registry: ToolRegistry
    settings: Settings
    custom_store: CustomToolStore
    workflow_store: WorkflowStore
    workflow_agents: dict = field(default_factory=dict)  # workflow_id -> 对应的复杂智能体
    mcp_manager: MCPManager | None = None
    session_store: SessionStore | None = None
    memory_service: MemoryService | None = None


def refresh_agents(state: AppState) -> None:
    """按当前设置/工具注册表/工作流库重建所有 Agent（简单 + 每套工作流各一个）。

    SimpleAgent 与 WorkflowAgent 的图都是懒构建并缓存的：工具注册表变了（自定义工具、MCP 工具增删）
    或模型/检索/工作流配置变了，都要重新 new 一个 Agent 才会在下一次请求取到新配置。
    """
    from ..agents import build_simple_agent
    from ..models import Complexity
    from ..workflows.builder import build_workflow_from_definition

    cfg = state.settings
    state.router.register(
        Complexity.SIMPLE, build_simple_agent(cfg, knowledge=state.knowledge, tool_registry=state.registry)
    )

    agents: dict = {}
    for item in state.workflow_store.items():
        try:
            agents[item["id"]] = build_workflow_from_definition(
                cfg, state.workflow_store.load(item["id"]), state.knowledge, state.registry
            )
        except Exception:
            _logger.exception("构建工作流失败，已跳过：%s", item.get("id"))
            continue  # 单套配置坏掉不影响其它工作流
    state.workflow_agents = agents

    active = state.workflow_store.active_id()
    fallback = agents.get(active) or next(iter(agents.values()), None)
    if fallback is None:
        fallback = build_workflow_from_definition(
            cfg, state.workflow_store.load(), state.knowledge, state.registry
        )
    state.router.register(Complexity.COMPLEX, fallback)

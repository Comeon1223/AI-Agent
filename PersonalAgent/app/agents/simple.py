"""简单任务智能体：LangChain 线性链（create_agent）。"""

from __future__ import annotations

from typing import Any

from app.tools.builtin import make_knowledge_search_tool

from .base import BaseAgent

DEFAULT_SYSTEM_PROMPT = "你是一个个人智能助手，回答要准确、简洁，能查资料时先查资料。"
# 单轮对话内模型调用上限：防止工具调用循环无限消耗 token（create_agent 默认上限 9999）
MAX_MODEL_CALLS_PER_RUN = 12


class SimpleAgent(BaseAgent):
    """LangChain 线性智能体：一个模型 + 一组工具 + 一组中间件。"""

    name = "simple_agent"

    def __init__(
        self,
        model: Any,
        tools: list | None = None,
        knowledge: Any = None,
        middlewares: list | None = None,
        system_prompt: str | None = None,
        tool_registry: Any = None,
    ) -> None:
        self._model = model
        self._tools = list(tools or [])
        self._knowledge = knowledge
        self._middlewares = list(middlewares or [])
        self._system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self._tool_registry = tool_registry
        self._graph: Any = None

    def _build_input(self, request: Any) -> dict:
        """简单智能体：把记忆上下文块并入当前问题（历史对话作为前置消息一并传入）。"""
        data = super()._build_input(request)
        context = str(data.pop("memory_context", "") or "").strip()
        if context and data.get("messages"):
            data["messages"][-1]["content"] = f"{context}\n\n【当前问题】\n{data['messages'][-1]['content']}"
        return data

    def create_agent(self):
        """构建并返回编好的图（create_agent 的产物）。

        工具在真正建图时（首次调用）才从 registry 取「当时的全量」，
        所以启动后才注册进来的 MCP 工具也能被用上。
        """
        from langchain.agents import create_agent

        merged: dict[str, Any] = {}
        for tool in self._tools:
            merged[getattr(tool, "name", str(tool))] = tool
        if self._tool_registry is not None:
            for tool in self._tool_registry.get_all():
                merged[tool.name] = tool
        if self._knowledge is not None and "search_knowledge" not in merged:
            merged["search_knowledge"] = make_knowledge_search_tool(self._knowledge)

        from langchain.agents.middleware import ModelCallLimitMiddleware

        middlewares = [
            *self._middlewares,
            ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS_PER_RUN, exit_behavior="end"),
        ]
        return create_agent(
            model=self._model,
            tools=list(merged.values()),
            system_prompt=self._system_prompt,
            middleware=middlewares,
        )

    def _compiled_graph(self):
        if self._graph is None:
            self._graph = self.create_agent()
        return self._graph

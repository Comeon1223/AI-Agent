"""复杂任务智能体：LangGraph 状态图（自定义节点/边/分支/并行）。"""

from __future__ import annotations

from typing import Any, Callable

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from .base import BaseAgent
from .state import AgentState


class WorkflowAgent(BaseAgent):
    """可编程的图智能体。

    用法：
        agent = WorkflowAgent()
        agent.add_node("retrieve", retrieve_fn)
        agent.add_node("generate", generate_fn)
        agent.add_edge(START, "retrieve")
        agent.add_edge("retrieve", "generate")
        agent.add_edge("generate", END)
    """

    name = "workflow_agent"

    def __init__(
        self,
        state_schema: type = AgentState,
        checkpointer: Any = None,
        store: Any = None,
    ) -> None:
        self._builder: StateGraph = StateGraph(state_schema)
        self._checkpointer = checkpointer or InMemorySaver()
        self._store = store
        self._graph: Any = None

    # ---------- 构图 API ----------
    def add_node(self, name: str, fn: Callable[[dict], dict]) -> None:
        """添加一个节点。fn 接收 state，返回要合并进 state 的 dict。"""
        self._builder.add_node(name, fn)

    def add_edge(self, start: str, end: str) -> None:
        """添加普通边。"""
        self._builder.add_edge(start, end)

    def add_conditional_edge(
        self,
        source: str,
        router: Callable[[dict], str],
        path_map: dict[str, str] | None = None,
    ) -> None:
        """添加条件边：router(state) 返回下一个节点名。"""
        if path_map is None:
            self._builder.add_conditional_edges(source, router)
        else:
            self._builder.add_conditional_edges(source, router, path_map)

    # ---------- 编译 ----------
    def compile(self):
        """编译图，返回 CompiledStateGraph。"""
        self._graph = self._builder.compile(
            checkpointer=self._checkpointer, store=self._store
        )
        return self._graph

    def _compiled_graph(self):
        if self._graph is None:
            self.compile()
        return self._graph

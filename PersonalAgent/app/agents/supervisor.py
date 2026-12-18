"""主管智能体：中心调度多个子 Agent。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.models import AgentResult, StreamChunk, UserRequest

from .base import BaseAgent


class MultiAgentMode(str, Enum):
    """多智能体协作模式。"""

    SUPERVISOR = "supervisor"
    HIERARCHICAL = "hierarchical"
    SWARM = "swarm"
    NETWORK = "network"


@dataclass
class HandoffTool:
    """移交工具：Swarm 模式下把控制权交给另一个 Agent。"""

    target_agent: str
    description: str = ""


class SupervisorAgent(BaseAgent):
    """中心调度：由主管 LLM 从 workers 里挑一个来执行任务。"""

    name = "supervisor_agent"

    def __init__(
        self,
        supervisor_llm: Any,
        workers: list[BaseAgent] | None = None,
        max_workers: int = 5,
    ) -> None:
        self._supervisor_llm = supervisor_llm
        self._workers: list[BaseAgent] = list(workers or [])
        self._max_workers = max_workers

    # ---------- 配置 ----------
    def add_worker(self, agent: BaseAgent) -> None:
        if len(self._workers) >= self._max_workers:
            raise ValueError(f"worker 数量已达上限：{self._max_workers}")
        self._workers.append(agent)

    # ---------- 路由 ----------
    def route(self, task: str) -> str:
        """用主管 LLM 选择处理该任务的 worker 名称。"""
        if not self._workers:
            return ""
        names = [worker.name for worker in self._workers]
        prompt = (
            "你是任务调度主管。根据下面的任务内容，从候选 worker 中选择最合适的一个。\n"
            f"候选 worker：{', '.join(names)}\n"
            f"任务：{task}\n"
            "只回答 worker 名称，不要解释。"
        )
        response = self._supervisor_llm.invoke(prompt)
        content = response.content if isinstance(response.content, str) else str(response.content)
        for name in names:
            if name in content:
                return name
        return names[0]

    def _pick_worker(self, request: UserRequest) -> BaseAgent:
        name = self.route(request.content)
        for worker in self._workers:
            if worker.name == name:
                return worker
        return self._workers[0]

    # ---------- 四个调用方式：委派给选中的 worker ----------
    def invoke(self, request: UserRequest) -> AgentResult:
        return self._pick_worker(request).invoke(request)

    def stream(self, request: UserRequest):
        yield from self._pick_worker(request).stream(request)

    async def ainvoke(self, request: UserRequest) -> AgentResult:
        return await self._pick_worker(request).ainvoke(request)

    async def astream(self, request: UserRequest):
        async for chunk in self._pick_worker(request).astream(request):
            yield chunk

    def _compiled_graph(self):
        raise NotImplementedError("SupervisorAgent 是调度器，没有自己的图")

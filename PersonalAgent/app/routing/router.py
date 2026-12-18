"""任务路由：按复杂度把请求分给不同的 Agent。"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.models import Complexity, UserRequest

# 简单启发式：出现这些词或问题很长 → 认为任务复杂
_COMPLEX_KEYWORDS = ("分析", "比较", "对比", "拆解", "规划", "计划", "方案", "步骤", "流程", "论证")


class AgentRouter:
    """智能体路由器。"""

    _NAME_TO_COMPLEXITY = {"simple": Complexity.SIMPLE, "complex": Complexity.COMPLEX}

    def __init__(self, agents: dict[Complexity, BaseAgent] | None = None) -> None:
        self._agents: dict[Complexity, BaseAgent] = dict(agents or {})

    def register(self, complexity: Complexity, agent: BaseAgent) -> None:
        """注册某种复杂度的 Agent（扩展点：新增 Agent 不用改 route）。"""
        self._agents[complexity] = agent

    def get(self, name: str) -> BaseAgent:
        """按名字取 Agent（simple / complex），用于前端显式指定、不走启发式。"""
        complexity = self._NAME_TO_COMPLEXITY.get(name)
        if complexity is None or complexity not in self._agents:
            raise KeyError(f"未知的智能体: {name}")
        return self._agents[complexity]

    def available(self) -> list[dict]:
        """当前可用的 Agent 列表（给前端选择器用）。"""
        return [
            {"key": name, "complexity": complexity.value}
            for name, complexity in self._NAME_TO_COMPLEXITY.items()
            if complexity in self._agents
        ]

    def route(self, request: UserRequest) -> BaseAgent:
        """为请求选择 Agent。"""
        complexity = request.complexity
        if complexity is None:
            complexity = Complexity.COMPLEX if self._is_complex(request) else Complexity.SIMPLE
            request.complexity = complexity

        if complexity not in self._agents:
            raise KeyError(f"未注册类型为 {complexity.value} 的 Agent")
        return self._agents[complexity]

    # ---------- 内部 ----------
    def _is_complex(self, request: UserRequest) -> bool:
        """启发式判断任务复杂度。"""
        content = request.content or ""
        if len(content) > 80:
            return True
        return any(keyword in content for keyword in _COMPLEX_KEYWORDS)

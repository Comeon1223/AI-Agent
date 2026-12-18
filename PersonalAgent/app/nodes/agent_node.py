"""智能体节点：把一个完整的子 Agent 包装成主图里的一个节点。

这是多智能体的扩展点：主图的节点 = 子 Agent。
"""

from __future__ import annotations

from typing import AsyncIterator

from langchain_core.messages import AIMessage

from ..agents.base import BaseAgent
from ..models import StreamChunk, UserRequest
from .base import WorkflowNode


class AgentNode(WorkflowNode):
    """包装一个 BaseAgent，作为工作流中的节点执行。"""

    def __init__(self, name: str, agent: BaseAgent) -> None:
        super().__init__(name)
        self.agent = agent

    @staticmethod
    def _to_request(state: dict) -> UserRequest:
        messages = state.get("messages") or []
        content = getattr(messages[-1], "content", str(messages[-1])) if messages else ""
        return UserRequest(content=str(content), session_id=state.get("session_id", "default"))

    def execute(self, state: dict) -> dict:
        result = self.agent.invoke(self._to_request(state))
        return {"messages": [AIMessage(content=result.answer)]}

    async def astream(self, state: dict) -> AsyncIterator[StreamChunk]:
        """透传子 Agent 的流式输出（不吞 chunk）。"""
        async for chunk in self.agent.astream(self._to_request(state)):
            yield chunk

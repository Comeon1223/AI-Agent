"""人在回路中间件：敏感工具调用前暂停，等人工 approve / edit / reject。

底层复用 LangChain 预置的 HumanInTheLoopMiddleware。
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import HumanInTheLoopMiddleware as _LangChainHITL

from .base import AgentMiddleware


class HumanInTheLoopMiddleware(AgentMiddleware):
    """敏感工具调用需要人工审批。"""

    def __init__(self, interrupt_on: dict[str, Any] | None = None) -> None:
        self.interrupt_on = interrupt_on or {}
        self._inner = _LangChainHITL(interrupt_on=self.interrupt_on)

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return None

    def after_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return self._inner.after_model(state, runtime)

    async def aafter_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return await self._inner.aafter_model(state, runtime)

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        return self._inner.wrap_tool_call(request, handler)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        return await self._inner.awrap_tool_call(request, handler)

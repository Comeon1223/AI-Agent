"""重试中间件：工具调用失败时自动重试（指数退避）。

底层复用 LangChain 预置的 ToolRetryMiddleware。
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import ToolRetryMiddleware as _LangChainRetry

from .base import AgentMiddleware


class RetryMiddleware(AgentMiddleware):
    """工具调用失败自动重试。"""

    def __init__(self, max_retries: int = 2) -> None:
        self.max_retries = max_retries
        self._inner = _LangChainRetry(max_retries=max_retries)

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return None

    def after_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return None

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        return self._inner.wrap_tool_call(request, handler)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        return await self._inner.awrap_tool_call(request, handler)

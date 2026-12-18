"""摘要中间件：对话过长时自动把旧消息压缩成摘要。

底层复用 LangChain 预置的 SummarizationMiddleware，
这里只做一层符合本项目契约的封装。
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import SummarizationMiddleware as _LangChainSummarization

from .base import AgentMiddleware


class SummarizationMiddleware(AgentMiddleware):
    """对话历史过长时触发摘要。"""

    def __init__(self, model: Any, trigger: dict | None = None, keep: Any = None) -> None:
        self.trigger = trigger or {"tokens": 4000}
        kwargs: dict[str, Any] = {"model": model, "trigger": self.trigger}
        if keep is not None:
            kwargs["keep"] = keep
        self._inner = _LangChainSummarization(**kwargs)

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return self._inner.before_model(state, runtime)

    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return await self._inner.abefore_model(state, runtime)

    def after_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return None

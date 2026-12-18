"""中间件基类。

继承 LangChain 的 AgentMiddleware，所以本项目的中间件可以直接传给
`create_agent(middleware=[...])` 使用。

约定钩子（见 uml/02-class.puml）：
- before_model(state, runtime) -> dict | None  每次模型调用前
- after_model(state, runtime)  -> dict | None  每次模型调用后
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from langchain.agents.middleware import AgentMiddleware as _LangChainMiddleware


class AgentMiddleware(_LangChainMiddleware, ABC):
    """中间件抽象基类。"""

    @abstractmethod
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """每次调用模型前执行。返回 dict 则合并进 state，返回 None 表示不改。"""

    @abstractmethod
    def after_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """每次调用模型后执行。"""

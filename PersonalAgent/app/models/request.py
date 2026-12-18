"""请求相关的数据契约。

`ChatRequest` 是 API 层入参（pydantic，FastAPI 需要）；
`UserRequest` 是 Router/Agent 的入参（内部传递）。
"""

from __future__ import annotations

from enum import Enum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


def _new_session_id() -> str:
    return uuid4().hex


class Complexity(str, Enum):
    """任务复杂度。"""

    SIMPLE = "simple"
    COMPLEX = "complex"


class ChatRequest(BaseModel):
    """POST /api/chat 的请求体。"""

    message: str = Field(..., min_length=1, description="用户问题")
    session_id: str = Field(
        default_factory=_new_session_id,
        description="会话 ID；不传则本次请求生成唯一值（不共享记忆，避免串话）",
    )
    stream: bool = Field(default=True, description="是否流式返回")
    agent: Literal["auto", "simple", "complex"] = Field(
        default="auto",
        description="指定智能体：simple / complex；auto 由路由按复杂度判断",
    )
    workflow_id: str = Field(
        default="",
        description="复杂智能体使用的工作流 id（GET /api/workflows 返回的 id）；不传用当前激活工作流",
    )
    show_process: bool = Field(
        default=False,
        description="是否推送执行流程事件（工作流节点、路由判断、工具调用等，SSE 里 type=process）",
    )
    use_memory: bool = Field(
        default=True,
        description="是否使用长期记忆（注入用户画像/相关记忆，并在回答后自动抽取）；会话摘要与最近对话始终启用",
    )


class UserRequest(BaseModel):
    """经过 Router 处理的请求对象。"""

    content: str
    complexity: Complexity | None = None
    session_id: str = Field(default_factory=_new_session_id)
    show_process: bool = False  # 是否在流式返回中附带执行流程事件
    use_memory: bool = True  # 是否使用长期记忆
    history: list[dict[str, str]] = Field(default_factory=list)  # 最近对话（显式传入，不依赖进程内检查点）
    context: str = ""  # 记忆上下文块（会话摘要 + 长期记忆）

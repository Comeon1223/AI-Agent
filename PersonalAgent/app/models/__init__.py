"""数据契约层。"""

from enum import Enum

from .chunk import ChunkType, StreamChunk
from .request import ChatRequest, Complexity, UserRequest
from .result import AgentResult
from .usage import TokenBudgetExceeded, UsageTracker


class CallMode(str, Enum):
    """Agent 的四种调用方式（对应 BaseAgent 的四个方法）。"""

    INVOKE = "invoke"
    STREAM = "stream"
    AINVOKE = "ainvoke"
    ASTREAM = "astream"


__all__ = [
    "AgentResult",
    "CallMode",
    "ChatRequest",
    "ChunkType",
    "Complexity",
    "StreamChunk",
    "TokenBudgetExceeded",
    "UsageTracker",
    "UserRequest",
]

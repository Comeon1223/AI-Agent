"""结果数据契约。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentResult:
    """一次 Agent 调用的完整结果（非流式返回时用）。"""

    answer: str
    sources: list[str] = field(default_factory=list)
    messages: list[Any] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)  # token 用量（输入/输出/缓存命中）

    def to_dict(self) -> dict:
        return {
            "answer": self.answer,
            "sources": self.sources,
            "usage": self.usage,
            "message_count": len(self.messages),
        }

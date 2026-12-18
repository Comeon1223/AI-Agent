"""流式数据契约。

所有 Agent 的输出都要翻译成 `StreamChunk`，前端只认这个格式。
新增 LangChain / LangGraph 的输出形态时，改 `from_langchain()` 一个地方即可。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from langchain_core.messages import AIMessageChunk, ToolMessage


class ChunkType(str, Enum):
    """流式块的类型。"""

    TOKEN = "token"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    CITATION = "citation"
    PROCESS = "process"  # 执行流程事件（节点/路由/工具等，show_process=True 时才推）
    USAGE = "usage"  # 本次请求的 token 用量（输入/输出/缓存命中）
    DONE = "done"
    ERROR = "error"


@dataclass
class StreamChunk:
    """一条流式输出。"""

    type: ChunkType
    content: str = ""
    metadata: dict = field(default_factory=dict)

    @classmethod
    def from_langchain(cls, chunk: Any) -> "StreamChunk":
        """把 LangChain / LangGraph 的单条流式输出翻译成 StreamChunk。

        兼容两种输入：
        - LangGraph `stream(stream_mode="messages")` 返回的 (message_chunk, metadata) 元组
        - 单独的 message_chunk 对象
        """
        metadata: dict = {}
        message = chunk
        if isinstance(chunk, tuple) and len(chunk) == 2:
            message, metadata = chunk

        # ToolMessage → 工具结果
        if isinstance(message, ToolMessage):
            return cls(
                type=ChunkType.TOOL_RESULT,
                content=str(message.content),
                metadata={
                    "name": getattr(message, "name", ""),
                    "tool_call_id": getattr(message, "tool_call_id", ""),
                },
            )

        # AIMessageChunk 带 tool_call_chunks → 工具调用意图
        # 注意：流式工具调用时，后续分片可能只有参数没有 name，这种不产出事件
        tool_calls = getattr(message, "tool_call_chunks", None)
        if tool_calls:
            names = [tc.get("name") for tc in tool_calls if tc.get("name")]
            if names:
                args = ""
                for tc in tool_calls:
                    if tc.get("name") and tc.get("args"):
                        args = str(tc["args"])[:300]
                        break
                if not args:
                    for tc in getattr(message, "tool_calls", None) or []:
                        if tc.get("args"):
                            args = str(tc["args"])[:300]
                            break
                return cls(
                    type=ChunkType.TOOL_CALL,
                    content="",
                    metadata={"tools": names, "args": args},
                )
            # 只有参数分片、没有 name 的块：作为 tool_args 片段透传（前端拼到步骤里）
            fragment = "".join(str(tc.get("args") or "") for tc in tool_calls)
            if fragment:
                return cls(
                    type=ChunkType.PROCESS,
                    content="",
                    metadata={"kind": "tool_args", "args": fragment[:300]},
                )

        # 普通文本 token
        content = getattr(message, "content", "")
        if isinstance(content, list):
            content = "".join(str(part) for part in content)
        return cls(type=ChunkType.TOKEN, content=str(content), metadata=dict(metadata or {}))

    def to_dict(self) -> dict:
        """序列化成前端可直接 JSON.parse 的 dict。"""
        return {
            "type": self.type.value,
            "content": self.content,
            "metadata": self.metadata,
        }

    @classmethod
    def done(cls) -> "StreamChunk":
        return cls(type=ChunkType.DONE)

    @classmethod
    def error(cls, message: str) -> "StreamChunk":
        return cls(type=ChunkType.ERROR, content=message)

    @classmethod
    def citation(cls, sources: list[str]) -> "StreamChunk":
        """引用来源事件（检索工具返回 artifact 时推送）。"""
        return cls(type=ChunkType.CITATION, content="", metadata={"sources": sources})

    @classmethod
    def process(cls, event: dict) -> "StreamChunk":
        """执行流程事件（节点开始/结束、路由判断、汇总等）。metadata 即事件本身。"""
        return cls(type=ChunkType.PROCESS, content="", metadata=dict(event or {}))

    @classmethod
    def usage(cls, stats: dict) -> "StreamChunk":
        """用量统计事件：input_tokens / output_tokens / cache_hit_tokens / total_tokens / calls。"""
        return cls(type=ChunkType.USAGE, content="", metadata=dict(stats or {}))

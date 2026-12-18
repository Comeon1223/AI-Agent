"""工具结果数据契约。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ToolResult:
    """一次工具调用的结果。"""

    content: str
    is_error: bool = False

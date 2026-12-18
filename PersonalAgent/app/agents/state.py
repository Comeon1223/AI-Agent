"""工作流状态定义。"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """LangGraph 的状态。

    - messages: 对话消息列表（add_messages 会把新消息追加进来）
    - context:  检索到的参考资料，供生成节点使用
    - sources:  检索命中的来源 doc_id 列表，供 AgentResult.sources 透传
    """

    messages: Annotated[list[Any], add_messages]
    context: str
    sources: list[str]

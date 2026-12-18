"""子图节点：把一张已编译的图包成一个节点，嵌进主图。"""

from __future__ import annotations

from typing import Any

from .base import WorkflowNode


class SubgraphNode(WorkflowNode):
    """包装一个 CompiledGraph 作为节点。"""

    def __init__(self, name: str, graph: Any) -> None:
        super().__init__(name)
        self.graph = graph

    def execute(self, state: dict) -> dict:
        result = self.graph.invoke({"messages": state.get("messages") or []})
        if isinstance(result, dict) and "messages" in result:
            return {"messages": result["messages"]}
        return {}

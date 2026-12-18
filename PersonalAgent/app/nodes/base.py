"""工作流节点基类。

节点是「可执行的单元」：接收 state，返回要合并进 state 的 dict。
继承 WorkflowNode 的类可以直接传给 WorkflowAgent.add_node(name, node)。
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class WorkflowNode(ABC):
    """节点抽象基类。"""

    def __init__(self, name: str) -> None:
        self.name = name

    @abstractmethod
    def execute(self, state: dict) -> dict:
        """执行节点，返回状态更新。"""

    def __call__(self, state: dict) -> dict:
        """让节点实例可以直接当 LangGraph 的节点函数用。"""
        return self.execute(state)

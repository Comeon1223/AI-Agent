"""Agent 工厂：把模型、知识库、工具组装成可直接使用的 Agent。"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START

from ..config import Settings
from .model_factory import build_model
from .simple import SimpleAgent
from .supervisor import SupervisorAgent
from .workflow import WorkflowAgent


def build_simple_agent(
    settings: Settings,
    knowledge: Any = None,
    tools: list | None = None,
    middlewares: list | None = None,
    system_prompt: str | None = None,
    tool_registry: Any = None,
) -> SimpleAgent:
    """组装简单任务 Agent（LangChain 线性链）。"""
    model = build_model(settings)
    return SimpleAgent(
        model=model,
        tools=tools,
        knowledge=knowledge,
        middlewares=middlewares,
        system_prompt=system_prompt,
        tool_registry=tool_registry,
    )


def build_workflow_agent(
    settings: Settings,
    knowledge: Any = None,
    top_k: int = 4,
) -> WorkflowAgent:
    """组装默认的复杂任务 Agent：检索 → 生成。

    想要自定义流程时，直接 new WorkflowAgent() 后自己 add_node / add_edge。
    """
    model = build_model(settings)
    agent = WorkflowAgent()

    def retrieve(state: dict) -> dict:
        messages = state.get("messages") or []
        query = getattr(messages[-1], "content", str(messages[-1])) if messages else ""
        context = ""
        sources: list[str] = []
        if knowledge is not None and query:
            chunks = knowledge.search(query, top_k=top_k)
            context = "\n\n".join(f"[{c.doc_id}] {c.content}" for c in chunks)
            sources = list(dict.fromkeys(c.doc_id for c in chunks))
        return {"context": context, "sources": sources}

    def generate(state: dict) -> dict:
        messages = state.get("messages") or []
        question = getattr(messages[-1], "content", str(messages[-1])) if messages else ""
        context = state.get("context") or ""
        prompt = question if not context else f"参考资料：\n{context}\n\n请根据资料回答问题：{question}"
        reply = model.invoke(prompt)
        return {"messages": [reply]}

    agent.add_node("retrieve", retrieve)
    agent.add_node("generate", generate)
    agent.add_edge(START, "retrieve")
    agent.add_edge("retrieve", "generate")
    agent.add_edge("generate", END)
    return agent


def build_supervisor_agent(settings: Settings, workers: list | None = None) -> SupervisorAgent:
    """组装主管 Agent（可选的多智能体扩展）。"""
    model = build_model(settings)
    return SupervisorAgent(supervisor_llm=model, workers=workers)

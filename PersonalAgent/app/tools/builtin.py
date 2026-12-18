"""内置工具：把知识库检索包装成 LangChain 工具。

这样知识库可以按「方式 B」被模型自主调用；
同样这个函数也能被 ToolRegistry.as_graph_nodes() 当成图节点。

返回 (content, artifact)：content 给模型看，artifact 带上来源 doc_id，
由 BaseAgent 收集进 AgentResult.sources、并以 CITATION 流式事件推出。
"""

from __future__ import annotations

from langchain_core.tools import StructuredTool

from ..knowledge.knowledge_base import KnowledgeBase


def make_knowledge_search_tool(kb: KnowledgeBase, top_k: int = 4) -> StructuredTool:
    """生成一个「检索知识库」的 LangChain 工具（返回内容 + 来源 artifact）。"""

    def _search(query: str) -> tuple[str, list[str]]:
        chunks = kb.search(query, top_k=top_k)
        if not chunks:
            return "知识库中没有找到相关资料。", []
        content = "\n\n".join(f"[{chunk.doc_id}] {chunk.content}" for chunk in chunks)
        sources = list(dict.fromkeys(chunk.doc_id for chunk in chunks))
        return content, sources

    return StructuredTool.from_function(
        func=_search,
        name="search_knowledge",
        description="检索个人知识库。输入一个查询语句，返回最相关的文档片段。",
        response_format="content_and_artifact",
    )

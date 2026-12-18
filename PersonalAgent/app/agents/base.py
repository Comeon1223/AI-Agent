"""Agent 抽象基类。

四个方法对应四种调用方式：
- invoke  同步一次性
- stream  同步流式
- ainvoke 异步一次性
- astream 异步流式

子类只需要提供「一个编好的 LangGraph 图」，四个方法由基类统一实现。
这就是开闭原则：新增 Agent 类型 = 继承 BaseAgent + 提供 _compiled_graph()。
"""

from __future__ import annotations

import asyncio
import logging
import os
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Iterator
from uuid import uuid4

from app.models import AgentResult, ChunkType, StreamChunk, UsageTracker, UserRequest

from ..config import settings
from ..security import redact

_logger = logging.getLogger(__name__)


def _budget_value(env_key: str, attr: str) -> int:
    """读取预算配置：优先环境变量（热生效），否则用 Settings 默认值；0 = 不限制。"""
    raw = os.environ.get(env_key)
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0, int(str(raw).strip()))
        except ValueError:
            pass
    try:
        return max(0, int(getattr(settings, attr, 0) or 0))
    except (TypeError, ValueError):
        return 0


def _new_tracker() -> UsageTracker:
    """每次请求的用量追踪器，附带单次请求 token / 模型调用预算护栏。"""
    return UsageTracker(
        max_tokens=_budget_value("PA_MAX_TOKENS_PER_REQUEST", "max_tokens_per_request"),
        max_calls=_budget_value("PA_MAX_MODEL_CALLS_PER_REQUEST", "max_model_calls_per_request"),
    )


class BaseAgent(ABC):
    """所有 Agent 的基类。"""

    name: str = "base_agent"
    # None = 所有节点的流式输出都透传；指定集合则只透传这些 langgraph 节点的输出
    # （多智能体工作流用它只放行「最终输出节点」，中间节点的 token 过滤掉）
    stream_nodes: set[str] | None = None
    # LangGraph 递归步数上限；None 用框架默认（25）。回环工作流会调大
    recursion_limit: int | None = None

    # ---------- 子类实现 ----------
    @abstractmethod
    def _compiled_graph(self):
        """返回已经编译好的 LangGraph 图（CompiledStateGraph）。"""

    # ---------- 公共实现 ----------
    def _build_input(self, request: UserRequest) -> dict:
        """把 UserRequest 转成图的标准输入。

        最近的对话历史由请求显式传入（来自会话存储），不依赖进程内检查点；
        记忆上下文放入 memory_context（工作流节点读取；简单智能体并入当前问题）。
        """
        messages: list[dict] = []
        for turn in getattr(request, "history", None) or []:
            if not isinstance(turn, dict):
                continue
            role = str(turn.get("role") or "").strip()
            content = str(turn.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": request.content})
        payload: dict = {"messages": messages}
        context = str(getattr(request, "context", "") or "").strip()
        if context:
            payload["memory_context"] = context
        return payload

    def _build_config(self, request: UserRequest, callbacks: list | None = None) -> dict:
        """每个请求使用独立的 thread_id：上下文由会话存储 + 摘要显式组装，检查点只服务本次请求。"""
        thread_id = f"{request.session_id or 'session'}:{uuid4().hex}"
        config: dict = {"configurable": {"thread_id": thread_id}}
        if self.recursion_limit:
            config["recursion_limit"] = self.recursion_limit
        if callbacks:
            config["callbacks"] = list(callbacks)
        return config

    async def _clear_thread(self, config: dict) -> None:
        """请求结束后清理本次检查点线程，避免 InMemorySaver 随请求数无限增长。"""
        thread_id = str((config.get("configurable") or {}).get("thread_id") or "")
        if not thread_id:
            return
        try:
            checkpointer = getattr(self._compiled_graph(), "checkpointer", None)
            delete = getattr(checkpointer, "delete_thread", None)
            if delete is None:
                return
            result = delete(thread_id)
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            pass

    @staticmethod
    def _collect_sources(state: dict, messages: list) -> list[str]:
        """汇总来源：state["sources"]（工作流检索节点）+ ToolMessage.artifact（工具检索）。"""
        sources: list[str] = []

        def add(item: object) -> None:
            text = str(item)
            if text and text not in sources:
                sources.append(text)

        for item in state.get("sources") or []:
            add(item)
        for message in messages:
            artifact = getattr(message, "artifact", None)
            if isinstance(artifact, (list, tuple)):
                for item in artifact:
                    add(item)
        return sources

    @staticmethod
    def _last_answer(messages: list) -> str:
        """取最后一条有文本的 AI 消息内容（跳过只有 tool_calls 的空消息）。"""
        for message in reversed(messages):
            if getattr(message, "type", "") == "ai":
                content = message.content if isinstance(message.content, str) else str(message.content)
                if content.strip():
                    return content
        return ""

    @staticmethod
    def _chunk_text(text: str, size: int = 24):
        """把整段文本切成若干小片（兜底流式推送用）。"""
        for index in range(0, len(text), size):
            yield text[index : index + size]

    @classmethod
    def _to_result(cls, state: dict) -> AgentResult:
        messages = list(state.get("messages") or [])
        return AgentResult(
            answer=cls._last_answer(messages),
            sources=cls._collect_sources(state, messages),
            messages=messages,
        )

    @staticmethod
    def _to_chunks(item) -> list[StreamChunk]:
        """一个事件 → 若干 StreamChunk：正常一块；工具返回带 artifact 时再补一条 CITATION。"""
        out: list[StreamChunk] = []

        chunk = StreamChunk.from_langchain(item)
        if not (chunk.type == ChunkType.TOKEN and not chunk.content):
            out.append(chunk)

        message = item[0] if isinstance(item, tuple) and len(item) == 2 else item
        artifact = getattr(message, "artifact", None)
        if isinstance(artifact, (list, tuple)) and artifact:
            out.append(StreamChunk.citation([str(source) for source in artifact]))
        return out

    def _stream_allowed(self, item) -> bool:
        """按 stream_nodes 白名单过滤流式事件；未设置则全放行。"""
        if self.stream_nodes is None:
            return True
        metadata = item[1] if isinstance(item, tuple) and len(item) == 2 else None
        if not isinstance(metadata, dict):
            return False
        return metadata.get("langgraph_node") in self.stream_nodes

    def _final_sources(self, config: dict) -> list[str]:
        """流结束后从最终状态取 sources（多智能体工作流的检索节点不产生 ToolMessage）。"""
        try:
            snapshot = self._compiled_graph().get_state(config)
        except Exception:
            return []
        values = getattr(snapshot, "values", None) or {}
        return self._collect_sources(values, list(values.get("messages") or []))

    async def _aget_state_values(self, config: dict) -> dict:
        """异步取最终图状态（优先 aget_state）；失败返回空 dict。"""
        try:
            graph = self._compiled_graph()
            aget_state = getattr(graph, "aget_state", None)
            snapshot = await aget_state(config) if aget_state is not None else graph.get_state(config)
        except Exception:
            return {}
        return getattr(snapshot, "values", None) or {}

    def invoke(self, request: UserRequest) -> AgentResult:
        state = self._compiled_graph().invoke(self._build_input(request), self._build_config(request))
        return self._to_result(state)

    def stream(self, request: UserRequest) -> Iterator[StreamChunk]:
        config = self._build_config(request)
        emitted_citation = False
        for item in self._compiled_graph().stream(
            self._build_input(request), config, stream_mode="messages"
        ):
            if not self._stream_allowed(item):
                continue
            for chunk in self._to_chunks(item):
                if chunk.type == ChunkType.PROCESS:
                    continue  # 同步流不支持流程事件（tool_args 等由 messages 派生）
                if chunk.type == ChunkType.CITATION:
                    emitted_citation = True
                yield chunk
        if not emitted_citation:
            sources = self._final_sources(config)
            if sources:
                yield StreamChunk.citation(sources)

    async def ainvoke(self, request: UserRequest) -> AgentResult:
        tracker = _new_tracker()
        config = self._build_config(request, [tracker])
        state = await self._compiled_graph().ainvoke(self._build_input(request), config)
        result = self._to_result(state)
        result.usage = tracker.summary()
        await self._clear_thread(config)
        return result

    async def astream(self, request: UserRequest) -> AsyncIterator[StreamChunk]:
        tracker = _new_tracker()
        config = self._build_config(request, [tracker])
        show_process = bool(getattr(request, "show_process", False))
        stream_mode: Any = ["messages", "custom"] if show_process else "messages"
        emitted_citation = False
        emitted_token = False

        if show_process:
            # 流程事件的第一条：告知前端当前用的是哪个 Agent
            yield StreamChunk.process({"kind": "agent", "name": self.name})

        try:
            async for item in self._compiled_graph().astream(
                self._build_input(request), config, stream_mode=stream_mode
            ):
                if show_process:
                    mode, payload = item  # 多模式时 LangGraph 返回 (mode, data)
                    if mode == "custom":
                        if isinstance(payload, dict):
                            if payload.get("kind") in ("token", "answer"):
                                # 节点通过 custom writer 直接写的答案 token
                                text = str(payload.get("content", ""))
                                if text:
                                    emitted_token = True
                                    yield StreamChunk(type=ChunkType.TOKEN, content=text)
                            else:
                                yield StreamChunk.process(payload)
                        continue
                    item = payload
                if not self._stream_allowed(item):
                    continue
                for chunk in self._to_chunks(item):
                    if chunk.type == ChunkType.PROCESS and not show_process:
                        continue  # 工具参数分片等由 messages 派生的事件：仅开启流程时推
                    if chunk.type == ChunkType.CITATION:
                        emitted_citation = True
                    if chunk.type == ChunkType.TOKEN and chunk.content:
                        emitted_token = True
                    yield chunk
        except Exception as exc:
            # 节点/模型异常（含 TokenBudgetExceeded）：记录日志并转成脱敏后的 error 事件
            _logger.exception("Agent 执行失败：%s", type(exc).__name__)
            usage = tracker.summary()
            if usage:
                yield StreamChunk.usage(usage)
            yield StreamChunk.error(redact(str(exc) or type(exc).__name__))
            await self._clear_thread(config)
            return

        # 收尾：取最终状态（补 citation；若最终回答没有以 token 形式流出来，兜底分片推送）
        if not emitted_citation or not emitted_token:
            values = await self._aget_state_values(config)
            if not emitted_citation:
                sources = self._collect_sources(values, list(values.get("messages") or []))
                if sources:
                    yield StreamChunk.citation(sources)
            if not emitted_token:
                answer = self._last_answer(list(values.get("messages") or []))
                if answer:
                    # 已生成完的答案（如最终节点带工具 / 多汇点合并）：分片逐帧推，前端能逐段渲染
                    for piece in self._chunk_text(answer):
                        yield StreamChunk(type=ChunkType.TOKEN, content=piece)
                        await asyncio.sleep(0.01)

        # 本次请求的 token 用量（所有节点/子 Agent 模型调用累加）
        usage = tracker.summary()
        if usage:
            yield StreamChunk.usage(usage)
        await self._clear_thread(config)

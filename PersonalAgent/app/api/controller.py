"""FastAPI 接入层：收 HTTP 请求，调 AgentRouter，把流式结果编码成 SSE。"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from ..config import ROOT
from ..models import (
    ChatRequest,
    ChunkType,
    Complexity,
    StreamChunk,
    TokenBudgetExceeded,
    UserRequest,
)
from ..routing import AgentRouter
from ..security import redact

_FRONTEND_INDEX = ROOT / "frontend" / "dist" / "index.html"
_logger = logging.getLogger(__name__)
# SSE 心跳间隔（秒）：节点长时间无 token 时发注释帧，避免代理/浏览器超时断流
SSE_HEARTBEAT_SECONDS = 15.0


def _describe_error(exc: BaseException) -> str:
    """把异常转成给用户看的脱敏描述（超时/网络类给明确提示）。"""
    text = str(exc) or exc.__class__.__name__
    lowered = text.lower()
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timed out" in lowered or "timeout" in lowered:
        return "模型调用超时，请稍后重试"
    if isinstance(exc, ConnectionError) or "connection" in lowered or "network" in lowered:
        return f"网络连接失败：{redact(text)}"
    return redact(text)


class ChatController:
    """聊天控制器：只做协议适配，不含业务逻辑。"""

    def __init__(self, router: AgentRouter, state=None) -> None:
        self._router = router
        self._state = state
        self.router = APIRouter()
        self.router.add_api_route("/", self.index, methods=["GET"])
        self.router.add_api_route("/api/agents", self.agents, methods=["GET"])
        self.router.add_api_route("/api/chat/stream", self.chat_stream, methods=["POST"])
        self.router.add_api_route("/api/chat", self.chat, methods=["POST"])
        self.router.add_api_route("/api/health", self.health, methods=["GET"])

    async def index(self) -> HTMLResponse:
        """GET /：托管 Vue 前端构建产物（未构建时提示先构建）。"""
        if not _FRONTEND_INDEX.exists():
            raise HTTPException(
                status_code=503,
                detail="前端尚未构建，请执行：cd frontend && npm install && npm run build",
            )
        return HTMLResponse(_FRONTEND_INDEX.read_text(encoding="utf-8"))

    def agents(self) -> dict:
        """GET /api/agents：当前可选的智能体列表。"""
        return {"agents": self._router.available()}

    def _pick_agent(self, req: ChatRequest, request: UserRequest):
        """显式 simple / complex 直接取；complex 可按 workflow_id 选对应工作流；auto 才走启发式。"""
        if req.agent == "simple":
            return self._router.get("simple")
        if req.agent == "complex":
            return self._workflow_agent(req.workflow_id) if req.workflow_id else self._router.get("complex")
        agent = self._router.route(request)
        if request.complexity == Complexity.COMPLEX and req.workflow_id:
            return self._workflow_agent(req.workflow_id)
        return agent

    def _workflow_agent(self, workflow_id: str):
        agents = getattr(self._state, "workflow_agents", None) or {}
        agent = agents.get(workflow_id)
        if agent is None:
            raise HTTPException(404, f"工作流不存在：{workflow_id}")
        return agent

    async def _prepare_request(self, req: ChatRequest) -> UserRequest:
        """组装本轮请求：最近对话历史 + 记忆上下文（会话摘要 + 长期记忆），不依赖进程内检查点。"""
        use_memory = bool(getattr(req, "use_memory", True))
        history: list[dict] = []
        context = ""
        service = getattr(self._state, "memory_service", None)
        if service is not None:
            try:
                history, context = await service.build_context(
                    req.session_id, req.message, use_long_term=use_memory
                )
            except Exception:
                _logger.exception(
                    "组装记忆上下文失败，降级为无记忆上下文 session_id=%s", req.session_id
                )
                history, context = [], ""
        return UserRequest(
            content=req.message,
            session_id=req.session_id,
            show_process=req.show_process,
            use_memory=use_memory,
            history=history,
            context=context,
        )

    async def chat_stream(self, req: ChatRequest, request: Request) -> StreamingResponse:
        """流式接口：SSE 逐块推送；支持心跳、客户端断开即取消，并保存已生成的部分结果。"""
        request_obj = await self._prepare_request(req)
        agent = self._pick_agent(req, request_obj)

        async def event_generator():
            parts: list[str] = []
            sources: list[str] = []
            events: list[dict] = []
            usage: dict = {}
            error = ""
            cancelled = False
            saved = False
            agen = agent.astream(request_obj).__aiter__()
            pending: asyncio.Future | None = None
            try:
                while True:
                    if await request.is_disconnected():
                        cancelled = True
                        _logger.info("客户端断开，取消生成 session_id=%s", req.session_id)
                        break
                    if pending is None:
                        pending = asyncio.ensure_future(agen.__anext__())
                    try:
                        # shield：心跳超时不会取消底层生成器，下一个循环继续等同一任务
                        chunk = await asyncio.wait_for(
                            asyncio.shield(pending), timeout=SSE_HEARTBEAT_SECONDS
                        )
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"  # SSE 注释心跳，前端忽略非 data: 帧
                        continue
                    except StopAsyncIteration:
                        pending = None
                        break
                    pending = None
                    self._collect_chunk(chunk, parts, sources, events, usage)
                    if chunk.type == ChunkType.ERROR:
                        error = chunk.content or ""
                    yield self._sse_encode(chunk)
            except asyncio.CancelledError:
                cancelled = True
                _logger.info("流式请求被取消 session_id=%s", req.session_id)
                raise
            except Exception as exc:  # 出错也要让前端收到 error 事件（信息已脱敏）
                _logger.exception("流式对话失败 session_id=%s", req.session_id)
                error = _describe_error(exc)
                try:
                    yield self._sse_encode(StreamChunk.error(error))
                except Exception:
                    pass
            else:
                if not cancelled:
                    self._save_turn(req, "".join(parts), sources, events, error, usage)
                    saved = True
                    yield self._sse_encode(StreamChunk.done())
            finally:
                if cancelled and not error:
                    error = "生成已取消"
                if pending is not None and not pending.done():
                    pending.cancel()
                    try:
                        await pending
                    except BaseException:
                        pass
                try:
                    aclose = getattr(agen, "aclose", None)
                    if aclose is not None:
                        await aclose()
                except BaseException:
                    pass
                if not saved:
                    self._save_turn(req, "".join(parts), sources, events, error, usage)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    async def chat(self, req: ChatRequest) -> dict:
        """非流式接口：一次性返回 JSON，同时保存本轮问答。"""
        request = await self._prepare_request(req)
        agent = self._pick_agent(req, request)
        try:
            result = await agent.ainvoke(request)
        except TokenBudgetExceeded as exc:
            _logger.warning("对话超出预算 session_id=%s: %s", req.session_id, exc)
            raise HTTPException(429, redact(str(exc))) from exc
        except Exception as exc:
            _logger.exception("对话执行失败 session_id=%s", req.session_id)
            raise HTTPException(502, _describe_error(exc)) from exc
        usage = dict(getattr(result, "usage", None) or {})
        self._save_turn(req, result.answer, list(result.sources or []), [], "", usage)
        return result.to_dict()

    # ---------- 会话历史 ----------
    @staticmethod
    def _collect_chunk(
        chunk: StreamChunk,
        parts: list[str],
        sources: list[str],
        events: list[dict],
        usage: dict,
    ) -> None:
        """把流式块归并成可回放的历史记录：正文、来源、流程事件、用量。"""
        if chunk.type == ChunkType.TOKEN:
            parts.append(chunk.content or "")
        elif chunk.type == ChunkType.CITATION:
            sources[:] = list(chunk.metadata.get("sources") or [])
        elif chunk.type == ChunkType.PROCESS:
            if chunk.metadata:
                events.append(dict(chunk.metadata))
        elif chunk.type == ChunkType.USAGE:
            usage.update(chunk.metadata or {})
        elif chunk.type == ChunkType.TOOL_CALL:
            events.append(
                {
                    "kind": "tool_call",
                    "tool": "、".join(chunk.metadata.get("tools") or []),
                    "args": chunk.metadata.get("args") or "",
                }
            )
        elif chunk.type == ChunkType.TOOL_RESULT:
            text = chunk.content or ""
            events.append(
                {
                    "kind": "tool_result",
                    "tool": chunk.metadata.get("name") or "",
                    "output": text[:4000],
                    "preview": text[:160],
                }
            )

    def _save_turn(
        self,
        req: ChatRequest,
        content: str,
        sources: list[str],
        events: list[dict],
        error: str = "",
        usage: dict | None = None,
    ) -> None:
        """把一轮问答追加到会话历史；存储不可用或失败不影响本次回答。"""
        store = getattr(self._state, "session_store", None)
        if store is None:
            return
        assistant = {
            "content": content or "",
            "sources": list(sources or []),
            "events": list(events or []),
            "usage": dict(usage or {}),
            "error": error or "",
        }
        saved = None
        try:
            saved = store.append_turn(
                req.session_id,
                user_content=req.message,
                assistant=assistant,
                agent=req.agent,
                workflow_id=req.workflow_id or "",
            )
        except Exception:
            _logger.exception("保存会话失败 session_id=%s", req.session_id)
            saved = None
        if saved is not None:
            service = getattr(self._state, "memory_service", None)
            if service is not None:
                try:
                    # 后台执行：滚动摘要 + 长期记忆自动抽取（不阻塞回答结束）
                    service.schedule_after_turn(
                        session_id=req.session_id,
                        user_text=req.message,
                        answer=content or "",
                        use_memory=bool(getattr(req, "use_memory", True)),
                        error=error or "",
                    )
                except Exception:
                    _logger.exception("记忆后台任务调度失败 session_id=%s", req.session_id)

    def health(self) -> dict:
        return {"status": "ok"}

    @staticmethod
    def _sse_encode(chunk: StreamChunk) -> str:
        """一条 StreamChunk → 一个 SSE 帧。"""
        return f"data: {json.dumps(chunk.to_dict(), ensure_ascii=False)}\n\n"

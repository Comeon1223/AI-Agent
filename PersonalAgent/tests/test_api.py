"""API 层与 SSE 流式自动化测试（FastAPI TestClient + 假 Agent，不依赖真实模型）。"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.app import _install_request_guard
from app.api.controller import ChatController
from app.api.session_routes import build_session_router
from app.api.workflow_routes import build_workflow_router
from app.models import (
    AgentResult,
    ChunkType,
    ChatRequest,
    StreamChunk,
    TokenBudgetExceeded,
    UsageTracker,
    UserRequest,
)
from app.sessions import SessionStore
from app.tools.registry import ToolRegistry
from app.workflows.store import WorkflowStore

HEADERS = {"X-PA-Client": "1"}


class _FakeAgent:
    def __init__(self, chunks: list[StreamChunk] | None = None, *, slow: bool = False, fail: bool = False):
        self.chunks = chunks or []
        self.slow = slow
        self.fail = fail
        self.stream_calls = 0

    async def astream(self, request: UserRequest):
        self.stream_calls += 1
        if self.fail:
            raise RuntimeError("boom api_key=sk-" + "c" * 24)
        if self.slow:
            yield StreamChunk(type=ChunkType.TOKEN, content="前")
            await asyncio.sleep(0.18)
            yield StreamChunk(type=ChunkType.TOKEN, content="后")
            return
        for chunk in self.chunks:
            yield chunk

    async def ainvoke(self, request: UserRequest) -> AgentResult:
        if self.fail:
            raise RuntimeError("boom")
        return AgentResult(answer="一次性回答", usage={"total_tokens": 12, "calls": 1})


class _FakeRouter:
    def __init__(self, agent: _FakeAgent) -> None:
        self.agent = agent

    def get(self, name: str) -> _FakeAgent:
        return self.agent

    def route(self, request: UserRequest) -> _FakeAgent:
        return self.agent

    def available(self) -> list[dict]:
        return []


class _State:
    def __init__(self, store: SessionStore, agent: _FakeAgent) -> None:
        self.session_store = store
        self.memory_service = None
        self.workflow_agents: dict = {}
        self.router = _FakeRouter(agent)


def _chat_app(store: SessionStore, agent: _FakeAgent) -> tuple[FastAPI, TestClient]:
    state = _State(store, agent)
    controller = ChatController(state.router, state)
    app = FastAPI()
    _install_request_guard(app)
    app.include_router(controller.router)
    app.include_router(build_session_router(state))
    return app, TestClient(app)


def _parse_sse(text: str) -> list[dict]:
    frames: list[dict] = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                frames.append(json.loads(line[5:].strip()))
    return frames


class TestChatSSE(unittest.TestCase):
    def test_stream_saves_turn_and_requires_client_header(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            agent = _FakeAgent(
                [
                    StreamChunk(type=ChunkType.TOKEN, content="你"),
                    StreamChunk(type=ChunkType.TOKEN, content="好"),
                    StreamChunk.usage({"input_tokens": 5, "output_tokens": 2, "total_tokens": 7, "calls": 1}),
                ]
            )
            _, client = _chat_app(store, agent)
            body = {"message": "打个招呼", "agent": "simple", "session_id": "sess1"}

            self.assertEqual(client.post("/api/chat/stream", json=body).status_code, 403)
            res = client.post("/api/chat/stream", json=body, headers=HEADERS)
            self.assertEqual(res.status_code, 200)
            frames = _parse_sse(res.text)
            tokens = "".join(f["content"] for f in frames if f["type"] == "token")
            self.assertEqual(tokens, "你好")
            self.assertTrue(any(f["type"] == "usage" for f in frames))
            self.assertEqual(frames[-1]["type"], "done")

            saved = store.get("sess1")
            self.assertIsNotNone(saved)
            self.assertEqual(saved["messages"][0]["content"], "打个招呼")
            self.assertEqual(saved["messages"][1]["content"], "你好")
            self.assertEqual(saved["messages"][1]["usage"]["total_tokens"], 7)

    def test_stream_error_is_redacted_and_saved(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            agent = _FakeAgent(fail=True)
            _, client = _chat_app(store, agent)
            res = client.post(
                "/api/chat/stream",
                json={"message": "hi", "agent": "simple", "session_id": "err1"},
                headers=HEADERS,
            )
            self.assertEqual(res.status_code, 200)
            frames = _parse_sse(res.text)
            errors = [f["content"] for f in frames if f["type"] == "error"]
            self.assertTrue(errors)
            self.assertIn("****", errors[0])
            self.assertNotIn("sk-" + "c" * 24, errors[0])
            saved = store.get("err1")
            self.assertIsNotNone(saved)
            self.assertTrue(saved["messages"][1]["error"])

    def test_heartbeat_comment_sent_while_waiting(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            agent = _FakeAgent(slow=True)
            _, client = _chat_app(store, agent)
            with patch("app.api.controller.SSE_HEARTBEAT_SECONDS", 0.05):
                res = client.post(
                    "/api/chat/stream",
                    json={"message": "慢回答", "agent": "simple", "session_id": "slow1"},
                    headers=HEADERS,
                )
            self.assertEqual(res.status_code, 200)
            self.assertIn(": ping", res.text)
            frames = _parse_sse(res.text)
            tokens = "".join(f["content"] for f in frames if f["type"] == "token")
            self.assertEqual(tokens, "前后")

    def test_stream_cancel_saves_partial_result(self):
        class _DisconnectingRequest:
            def __init__(self, allow_checks: int = 1) -> None:
                self.calls = 0
                self.allow_checks = allow_checks

            async def is_disconnected(self) -> bool:
                self.calls += 1
                return self.calls > self.allow_checks

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            agent = _FakeAgent(
                [
                    StreamChunk(type=ChunkType.TOKEN, content="第一段"),
                    StreamChunk(type=ChunkType.TOKEN, content="第二段"),
                ]
            )
            state = _State(store, agent)
            controller = ChatController(state.router, state)
            req = ChatRequest(message="长回答", agent="simple", session_id="cancel1")

            async def _run() -> list[str]:
                response = await controller.chat_stream(req, _DisconnectingRequest(1))
                parts: list[str] = []
                async for part in response.body_iterator:
                    parts.append(part.decode() if isinstance(part, bytes) else str(part))
                return parts

            pieces = asyncio.run(_run())
            joined = "".join(pieces)
            self.assertIn("第一段", joined)
            self.assertNotIn("第二段", joined)
            saved = store.get("cancel1")
            self.assertIsNotNone(saved)
            self.assertEqual(saved["messages"][1]["content"], "第一段")
            self.assertEqual(saved["messages"][1]["error"], "生成已取消")

    def test_non_stream_chat_returns_answer(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            agent = _FakeAgent()
            _, client = _chat_app(store, agent)
            res = client.post(
                "/api/chat",
                json={"message": "一次性", "agent": "simple", "session_id": "once1"},
                headers=HEADERS,
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["answer"], "一次性回答")
            self.assertEqual(store.get("once1")["messages"][1]["content"], "一次性回答")


class TestUsageBudget(unittest.TestCase):
    @staticmethod
    def _response(input_tokens: int, output_tokens: int):
        class _Message:
            usage_metadata = {"input_tokens": input_tokens, "output_tokens": output_tokens}
            response_metadata: dict = {}

        class _Generation:
            message = _Message()

        class _Response:
            llm_output: dict = {}
            generations = [[_Generation()]]

        return _Response()

    def test_token_and_call_budget_raise(self):
        self.assertTrue(UsageTracker.raise_error)
        tracker = UsageTracker(max_tokens=10)
        self.assertEqual(tracker.summary(), {})
        with self.assertRaises(TokenBudgetExceeded) as ctx:
            tracker.on_llm_end(self._response(8, 4))
        self.assertIn("上限 10", str(ctx.exception))
        self.assertEqual(tracker.input_tokens, 8)
        self.assertEqual(tracker.output_tokens, 4)

        calls = UsageTracker(max_calls=1)
        calls.on_llm_end(self._response(1, 1))
        with self.assertRaises(TokenBudgetExceeded):
            calls.on_llm_end(self._response(1, 1))

    def test_zero_limit_means_unlimited(self):
        tracker = UsageTracker(max_tokens=0, max_calls=0)
        for _ in range(3):
            tracker.on_llm_end(self._response(100, 50))
        self.assertEqual(tracker.summary()["total_tokens"], 450)


class TestWorkflowAndSessionAPI(unittest.TestCase):
    def test_legacy_json_sessions_migrate_to_sqlite(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            legacy = {
                "id": "old1",
                "title": "旧会话",
                "created_at": "2026-01-01T10:00:00.000",
                "updated_at": "2026-01-01T10:05:00.000",
                "messages": [{"role": "user", "content": "旧问题"}],
            }
            (root / "old1.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
            (root / "_folders.json").write_text(
                json.dumps(
                    {
                        "folders": [{"id": "fld_old", "name": "旧分组", "created_at": "2026-01-01T10:00:00.000"}],
                        "assignments": {"old1": "fld_old"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store = SessionStore(root)
            self.assertTrue((root / "sessions.db").exists())
            self.assertEqual(store.get("old1")["title"], "旧会话")
            items = store.list()
            self.assertEqual(items[0]["folder_id"], "fld_old")
            folders = store.list_folders()
            self.assertEqual(folders[0]["name"], "旧分组")
            self.assertEqual(folders[0]["count"], 1)

            # 再次打开不会重复迁移/重复计数
            store2 = SessionStore(root)
            self.assertEqual(len(store2.list()), 1)
            self.assertEqual(store2.list_folders()[0]["count"], 1)

    def test_session_routes_with_guard(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")
            state = SimpleNamespace(session_store=store)
            app = FastAPI()
            _install_request_guard(app)
            app.include_router(build_session_router(state))
            client = TestClient(app)

            self.assertEqual(client.post("/api/session-folders", json={"name": "分组"}).status_code, 403)
            created = client.post("/api/session-folders", json={"name": "分组"}, headers=HEADERS)
            self.assertEqual(created.status_code, 200)
            folder = created.json()["folder"]

            store.append_turn("s1", user_content="q", assistant={"content": "a"})
            moved = client.patch("/api/sessions/s1", json={"folder_id": folder["id"]}, headers=HEADERS)
            self.assertEqual(moved.status_code, 200)
            self.assertEqual(moved.json()["folder_id"], folder["id"])
            listing = client.get("/api/sessions").json()
            self.assertEqual(listing["items"][0]["folder_id"], folder["id"])
            self.assertEqual(listing["folders"][0]["count"], 1)

    def test_workflow_api_protects_secrets_and_reports_supervisor_counts(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = WorkflowStore(Path(tmp) / "workflows.json")
            state = SimpleNamespace(workflow_store=store, registry=ToolRegistry())
            app = FastAPI()
            _install_request_guard(app)
            app.include_router(build_workflow_router(state))
            client = TestClient(app)
            raw_key = "sk-" + "d" * 24

            with patch("app.api.workflow_routes.refresh_agents", lambda s: None), patch(
                "app.security.save_env", side_effect=lambda updates: os.environ.update(updates)
            ):
                try:
                    created = client.post(
                        "/api/workflows",
                        json={"name": "主管流", "template": "supervisor"},
                        headers=HEADERS,
                    )
                    self.assertEqual(created.status_code, 200, created.text)
                    body = created.json()
                    self.assertEqual(body["orchestration"], "supervisor")
                    self.assertEqual(body["node_count"], 3)
                    self.assertEqual(body["edge_count"], 0)

                    listing = client.get("/api/workflows").json()
                    item = next(i for i in listing["items"] if i["id"] == body["id"])
                    self.assertEqual(item["orchestration"], "supervisor")
                    self.assertEqual(item["edge_count"], 0)

                    payload = dict(body["workflow"])
                    payload["id"] = body["id"]
                    payload["nodes"][0]["model"] = {"model": "", "base_url": "", "api_key": raw_key}
                    # 残留在主管编排里的旧连线也不应计入有效连线数
                    payload["edges"] = [
                        {"source": payload["nodes"][0]["id"], "target": payload["nodes"][1]["id"]},
                        {"source": payload["nodes"][1]["id"], "target": payload["nodes"][2]["id"]},
                    ]
                    saved = client.put("/api/workflow", json=payload, headers=HEADERS)
                    self.assertEqual(saved.status_code, 200, saved.text)
                    saved_body = saved.json()
                    self.assertEqual(saved_body["edge_count"], 0)
                    node_model = saved_body["workflow"]["nodes"][0]["model"]
                    self.assertEqual(node_model["api_key"], "")
                    self.assertTrue(node_model["has_api_key"])

                    raw_store = (Path(tmp) / "workflows.json").read_text(encoding="utf-8")
                    self.assertNotIn(raw_key, raw_store)
                    self.assertIn("@env:PA_WF_KEY_", raw_store)
                finally:
                    for key in [
                        k for k, v in os.environ.items() if k.startswith("PA_WF_KEY_") and v == raw_key
                    ]:
                        os.environ.pop(key, None)


class TestRerank(unittest.TestCase):
    def test_rerank_prefers_keyword_coverage_and_knowledge_search_limits(self):
        from app.knowledge.knowledge_base import KnowledgeBase
        from app.knowledge.models import Chunk, SearchHit
        from app.knowledge.rerank import rerank_hits

        irrelevant = SearchHit(
            chunk=Chunk(chunk_id="a", doc_id="d1", content="完全无关的内容"), score=0.80
        )
        relevant = SearchHit(
            chunk=Chunk(chunk_id="b", doc_id="d2", content="RAG 是检索增强生成，检索增强生成很常用"),
            score=0.70,
        )
        ranked = rerank_hits("什么是检索增强生成", [irrelevant, relevant], weight=0.3)
        self.assertEqual(ranked[0].chunk.chunk_id, "b")
        self.assertGreater(ranked[0].score, 0.0)

        class _Embedding:
            def embed_query(self, query: str):
                return [0.1, 0.2]

        class _Store:
            def __init__(self) -> None:
                self.requested = 0

            def search(self, vector, top_k: int):
                self.requested = top_k
                return [irrelevant, relevant][:top_k]

        store = _Store()
        kb = KnowledgeBase(
            loader=None,  # type: ignore[arg-type]
            splitter=None,  # type: ignore[arg-type]
            embedding=_Embedding(),  # type: ignore[arg-type]
            store=store,  # type: ignore[arg-type]
            rerank_weight=0.3,
            min_score=0.0,
        )
        hits = kb.search_with_scores("检索增强生成", top_k=1)
        self.assertEqual(hits[0].chunk.chunk_id, "b")
        self.assertEqual(store.requested, 3)  # top_k * 3 多召回
        self.assertEqual(kb.search_with_scores("检索增强生成", top_k=0), [])

        strict = KnowledgeBase(
            loader=None,  # type: ignore[arg-type]
            splitter=None,  # type: ignore[arg-type]
            embedding=_Embedding(),  # type: ignore[arg-type]
            store=store,  # type: ignore[arg-type]
            rerank_weight=0.0,
            min_score=0.99,
        )
        self.assertEqual(strict.search_with_scores("检索增强生成", top_k=2), [])


if __name__ == "__main__":
    unittest.main()

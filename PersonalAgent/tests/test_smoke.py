"""冒烟测试：不依赖网络和外部服务，验证各层可独立使用。"""

from __future__ import annotations

import unittest

from app.models import ChunkType, Complexity, StreamChunk, UserRequest
from app.knowledge.models import Chunk, Document
from app.knowledge.splitter import ParagraphSplitter
from app.knowledge.embedding import BGEEmbedding, DEFAULT_QUERY_INSTRUCTION
from app.knowledge.chroma_store import ChromaStore
from app.tools.registry import ToolRegistry
from app.routing.router import AgentRouter


class TestModels(unittest.TestCase):
    def test_stream_chunk_done_and_error(self):
        self.assertEqual(StreamChunk.done().type, ChunkType.DONE)
        self.assertEqual(StreamChunk.error("x").content, "x")

    def test_stream_chunk_from_text_chunk(self):
        class FakeChunk:
            content = "hello"
            tool_call_chunks = []

        chunk = StreamChunk.from_langchain(FakeChunk())
        self.assertEqual(chunk.type, ChunkType.TOKEN)
        self.assertEqual(chunk.content, "hello")

    def test_stream_chunk_to_dict(self):
        c = StreamChunk(ChunkType.TOKEN, "hi", {"k": 1})
        self.assertEqual(c.to_dict(), {"type": "token", "content": "hi", "metadata": {"k": 1}})


class TestSplitter(unittest.TestCase):
    def test_short_document_returns_one_chunk(self):
        splitter = ParagraphSplitter(chunk_size=100, chunk_overlap=10)
        chunks = splitter.split([Document(doc_id="d1", content="短文档。")])
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].chunk_id, "d1::0000")

    def test_long_paragraph_splits_with_overlap(self):
        splitter = ParagraphSplitter(chunk_size=30, chunk_overlap=5)
        text = "苹果是红色的。香蕉是黄色的。葡萄是紫色的。西瓜是绿色的。橘子是橙色的。"
        chunks = splitter.split([Document(doc_id="d1", content=text)])
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            self.assertLessEqual(len(c.content), 30)


class TestEmbeddingConstants(unittest.TestCase):
    def test_query_instruction(self):
        self.assertTrue(DEFAULT_QUERY_INSTRUCTION.endswith("："))


class TestChromaStore(unittest.TestCase):
    def test_roundtrip_and_reset(self):
        import shutil
        from pathlib import Path

        d = Path("storage/_test_store")
        if d.exists():
            shutil.rmtree(d)

        store = ChromaStore(d, collection="test_store_coll")
        store.add([Chunk("c1", "d1", "hello", {"source": "a.md"}, [0.1] * 8)])
        self.assertEqual(store.count(), 1)
        hits = store.search([0.1] * 8, 1)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].chunk.content, "hello")

        store.reset()
        self.assertEqual(store.count(), 0)
        shutil.rmtree(d, ignore_errors=True)


class TestRouter(unittest.TestCase):
    def setUp(self):
        class DummyAgent:
            name = "dummy"

        self.simple = DummyAgent()
        self.complex = DummyAgent()
        self.router = AgentRouter({Complexity.SIMPLE: self.simple, Complexity.COMPLEX: self.complex})

    def test_simple_routing(self):
        req = UserRequest(content="你好")
        self.assertIs(self.router.route(req), self.simple)
        self.assertEqual(req.complexity, Complexity.SIMPLE)

    def test_complex_routing_by_keyword(self):
        req = UserRequest(content="请分析一下这个方案的步骤")
        self.assertIs(self.router.route(req), self.complex)

    def test_explicit_complexity_wins(self):
        req = UserRequest(content="你好", complexity=Complexity.COMPLEX)
        self.assertIs(self.router.route(req), self.complex)


class TestToolRegistry(unittest.TestCase):
    def test_register_and_nodes(self):
        from langchain_core.tools import tool

        @tool
        def hello(name: str) -> str:
            """say hello"""
            return f"hello {name}"

        reg = ToolRegistry()
        reg.register(hello)
        self.assertEqual(reg.count(), 1)
        self.assertEqual([t.name for t in reg.get_all()], ["hello"])
        nodes = reg.as_graph_nodes()
        self.assertIn("hello", nodes)
        # 节点可执行
        out = nodes["hello"]({"messages": [{"role": "user", "content": "world"}]})
        self.assertIn("messages", out)


class TestSessionAndSources(unittest.TestCase):
    def test_chat_request_generates_unique_session(self):
        from app.models import ChatRequest

        a = ChatRequest(message="hi")
        b = ChatRequest(message="hi")
        self.assertTrue(a.session_id)
        self.assertNotEqual(a.session_id, b.session_id)
        self.assertEqual(ChatRequest(message="hi", session_id="s1").session_id, "s1")

    def test_to_result_collects_sources(self):
        from langchain_core.messages import AIMessage, ToolMessage

        from app.agents.base import BaseAgent

        state = {
            "messages": [
                ToolMessage(content="x", tool_call_id="1", artifact=["doc1", "doc2"]),
                AIMessage(content="答案"),
            ],
            "sources": ["doc1", "doc3"],
        }
        result = BaseAgent._to_result(state)
        self.assertEqual(result.answer, "答案")
        self.assertEqual(result.sources, ["doc1", "doc3", "doc2"])

    def test_to_chunks_emits_citation(self):
        from langchain_core.messages import ToolMessage

        from app.agents.base import BaseAgent

        msg = ToolMessage(content="result", tool_call_id="1", artifact=["doc1"])
        chunks = BaseAgent._to_chunks((msg, {}))
        self.assertEqual([c.type for c in chunks], [ChunkType.TOOL_RESULT, ChunkType.CITATION])
        self.assertEqual(chunks[1].metadata["sources"], ["doc1"])


class TestMCPConfig(unittest.TestCase):
    def test_disabled_when_transport_empty(self):
        import asyncio

        from app.config import Settings
        from app.tools.mcp_runtime import MCPRuntime
        from app.tools.registry import ToolRegistry

        cfg = Settings(mcp_transport="", mcp_stdio_command="")
        self.assertIsNone(asyncio.run(MCPRuntime.start(cfg, ToolRegistry())))

    def test_missing_command_raises(self):
        import asyncio

        from app.config import Settings
        from app.tools.mcp_runtime import MCPRuntime
        from app.tools.registry import ToolRegistry

        cfg = Settings(mcp_transport="stdio", mcp_stdio_command="")
        with self.assertRaises(ValueError) as ctx:
            asyncio.run(MCPRuntime.start(cfg, ToolRegistry()))
        self.assertIn("PA_MCP_STDIO_COMMAND", str(ctx.exception))


class TestMCPMultiServer(unittest.TestCase):
    def test_server_store_crud_and_legacy_migration(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        from app.tools.mcp_servers import MCPServerStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / "mcp_servers.json"
            legacy = SimpleNamespace(
                mcp_transport="streamable_http",
                mcp_stdio_command="",
                mcp_sse_url="",
                mcp_http_url="https://mcp.amap.com/mcp?key=abc",
            )
            store = MCPServerStore(path, legacy=legacy)
            items = store.list()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].id, "legacy")
            self.assertEqual(items[0].transport, "streamable_http")
            self.assertEqual(items[0].url, "https://mcp.amap.com/mcp?key=abc")
            self.assertTrue(items[0].name)

            a = store.add({"name": "A 服务", "transport": "streamable_http", "url": "http://127.0.0.1:9001/mcp"})
            b = store.add({"transport": "stdio", "command": "python -m demo"})
            self.assertTrue(a.id.startswith("mcp_"))
            self.assertEqual(b.transport, "stdio")
            self.assertEqual(len(store.list()), 3)
            # 持久化后新实例仍能读到
            store2 = MCPServerStore(path)
            self.assertEqual([item.id for item in store2.list()], ["legacy", a.id, b.id])

            self.assertEqual(store2.update(a.id, {"name": "A 改名"}).name, "A 改名")
            self.assertEqual(
                store2.update(b.id, {"transport": "streamable_http", "url": "http://x/mcp", "command": ""}).url,
                "http://x/mcp",
            )
            self.assertTrue(store2.remove(b.id))
            self.assertFalse(store2.remove(b.id))

            with self.assertRaises(ValueError):
                store2.add({"transport": "stdio"})
            with self.assertRaises(ValueError):
                store2.add({"transport": "streamable_http", "url": "ftp://x"})
            with self.assertRaises(KeyError):
                store2.update("ghost", {"name": "x"})

    def test_manager_keeps_servers_independent_and_swallows_close_errors(self):
        import asyncio
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from langchain_core.tools import StructuredTool

        import app.tools.mcp_manager as mm
        from app.tools.mcp_manager import MCPManager
        from app.tools.mcp_servers import MCPServerStore
        from app.tools.registry import ToolRegistry

        def make_tool(name):
            def func(query: str = "") -> str:
                """desc"""
                return name

            tool = StructuredTool.from_function(func)
            return tool.model_copy(update={"name": name})

        tools_map = {
            "http://a/mcp": ["search", "fetch"],
            "http://b/mcp": ["search", "weather"],
        }

        class FakeClient:
            def __init__(self, transport):
                self.transport = transport
                self.closed = False

            async def connect(self):
                if self.transport.mcp_http_url not in tools_map:
                    # 模拟 MCP SDK 连接失败时抛出的是 CancelledError（BaseException）
                    raise asyncio.CancelledError("Cancelled via cancel scope")

            async def as_langchain_tools(self):
                return [make_tool(name) for name in tools_map[self.transport.mcp_http_url]]

            async def close(self):
                self.closed = True
                if self.transport.mcp_http_url == "http://b/mcp":
                    # 模拟 SDK 跨任务关闭时抛 cancel scope 错误
                    raise RuntimeError("Attempted to exit cancel scope in a different task")

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = MCPServerStore(Path(tmp) / "mcp_servers.json")
            registry = ToolRegistry()
            a = store.add({"name": "A", "transport": "streamable_http", "url": "http://a/mcp"})
            b = store.add({"name": "B", "transport": "streamable_http", "url": "http://b/mcp"})
            bad = store.add({"name": "Bad", "transport": "streamable_http", "url": "http://bad/mcp"})
            manager = MCPManager(store, registry)

            with patch.object(mm, "MCPClient", FakeClient), patch.object(
                mm, "build_transport", side_effect=lambda options: options
            ):

                async def scenario():
                    await manager.connect(a.id)
                    await manager.connect(b.id)
                    # 两个服务同时在线：A 的工具未被 B 覆盖
                    self.assertIsNotNone(registry.get("search"))
                    self.assertIsNotNone(registry.get("fetch"))
                    self.assertIsNotNone(registry.get("weather"))
                    self.assertEqual(manager.server(a.id)["tools"], ["search", "fetch"])
                    self.assertTrue(manager.is_connected(a.id) and manager.is_connected(b.id))
                    # B 的 search 重名 → 自动加前缀
                    b_tools = manager.server(b.id)["tools"]
                    self.assertEqual(len(b_tools), 2)
                    self.assertIn("weather", b_tools)
                    self.assertNotIn("search", b_tools)

                    # 断开 B 时底层 close 抛错：仍成功、B 工具注销、A 不受影响
                    result = await manager.disconnect(b.id)
                    self.assertFalse(result["connected"])
                    self.assertTrue(manager.is_connected(a.id))
                    self.assertIsNotNone(registry.get("fetch"))
                    self.assertIsNone(registry.get("weather"))
                    self.assertIsNotNone(registry.get("search"))
                    # 幂等：再次断开不报错
                    again = await manager.disconnect(b.id)
                    self.assertFalse(again["connected"])
                    self.assertIsNotNone(registry.get("search"))

                    # 单个服务连接失败不影响已连接服务，错误可读
                    with self.assertRaises(RuntimeError):
                        await manager.connect(bad.id)
                    self.assertTrue(manager.server(bad.id)["error"].startswith("MCP 连接失败"))
                    self.assertFalse(manager.server(bad.id)["connected"])
                    self.assertTrue(manager.is_connected(a.id))
                    self.assertIsNotNone(registry.get("fetch"))

                    # 启动自动连接：失败的服务被跳过，其他正常
                    await manager.close_all()
                    self.assertIsNone(registry.get("search"))
                    await manager.connect_enabled()
                    self.assertTrue(manager.is_connected(a.id))
                    self.assertTrue(manager.is_connected(b.id))
                    self.assertFalse(manager.is_connected(bad.id))
                    await manager.close_all()

                asyncio.run(scenario())


class TestRouterNames(unittest.TestCase):
    def test_get_and_available(self):
        simple, complex_ = object(), object()
        router = AgentRouter({Complexity.SIMPLE: simple, Complexity.COMPLEX: complex_})

        self.assertIs(router.get("simple"), simple)
        self.assertIs(router.get("complex"), complex_)
        with self.assertRaises(KeyError):
            router.get("unknown")
        self.assertEqual([a["key"] for a in router.available()], ["simple", "complex"])


class TestCustomTools(unittest.TestCase):
    def test_validate_spec(self):
        from app.tools.custom import CustomToolError, validate_spec

        spec = validate_spec({"name": "weather", "url": "https://example.com/w"})
        self.assertEqual(spec["method"], "GET")
        self.assertEqual(spec["param"], "query")

        with self.assertRaises(CustomToolError):
            validate_spec({"name": "bad name", "url": "https://example.com"})
        with self.assertRaises(CustomToolError):
            validate_spec({"name": "ok", "url": "ftp://example.com"})
        with self.assertRaises(CustomToolError):
            validate_spec({"name": "ok", "url": "https://example.com", "method": "PUT"})

    def test_store_roundtrip(self):
        import tempfile
        from pathlib import Path

        from app.tools.custom import CustomToolStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = CustomToolStore(Path(tmp) / "tools.json")
            store.add({"name": "t1", "url": "https://example.com"})
            store.add({"name": "t2", "url": "https://example.com"})
            self.assertEqual([s["name"] for s in store.load()], ["t1", "t2"])
            self.assertTrue(store.remove("t1"))
            self.assertFalse(store.remove("t1"))
            self.assertEqual([s["name"] for s in store.load()], ["t2"])

    def test_registry_sources(self):
        from langchain_core.tools import tool

        @tool
        def demo(query: str) -> str:
            """demo tool"""
            return query

        reg = ToolRegistry()
        reg.register(demo, source="custom")
        self.assertEqual(reg.source_of("demo"), "custom")
        self.assertEqual(reg.list_info()[0]["source"], "custom")
        self.assertTrue(reg.unregister("demo"))
        self.assertIsNone(reg.get("demo"))


class TestWorkflowDefinition(unittest.TestCase):
    def test_default_workflow_is_dag_with_parallel_branches(self):
        from app.workflows.definition import default_workflow

        wf = default_workflow().normalized()
        self.assertEqual([n.id for n in wf.nodes], ["researcher", "planner", "writer", "reviewer"])
        self.assertEqual([n.name for n in wf.nodes][:2], ["资料检索员", "思路拆解师"])
        self.assertEqual(wf.incoming_map()["writer"], ["researcher", "planner"])
        self.assertEqual([n.id for n in wf.sinks()], ["reviewer"])
        layers = [[n.id for n in layer] for layer in wf.layers()]
        self.assertEqual(layers, [["researcher", "planner"], ["writer"], ["reviewer"]])
        self.assertTrue(wf.nodes[0].use_knowledge)

    def test_edges_define_order(self):
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

        wf = WorkflowDef(
            name="x",
            nodes=[
                WorkflowNodeDef(id="a", name="甲"),
                WorkflowNodeDef(id="b", name="乙"),
                WorkflowNodeDef(id="c", name="丙"),
            ],
            edges=[WorkflowEdgeDef(source="a", target="c"), WorkflowEdgeDef(source="b", target="c")],
        ).normalized()
        self.assertEqual([[n.name for n in layer] for layer in wf.layers()], [["甲", "乙"], ["丙"]])
        self.assertEqual([n.id for n in wf.sinks()], ["c"])

    def test_validation_errors(self):
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef, parse_workflow

        def expect_error(wf):
            with self.assertRaises(ValueError):
                wf.normalized()

        expect_error(WorkflowDef(nodes=[]))
        expect_error(WorkflowDef(nodes=[WorkflowNodeDef(id="a"), WorkflowNodeDef(id="a")]))
        expect_error(WorkflowDef(nodes=[WorkflowNodeDef(id="finalize")]))
        expect_error(
            WorkflowDef(nodes=[WorkflowNodeDef(id="a")], edges=[WorkflowEdgeDef(source="a", target="ghost")])
        )
        expect_error(
            WorkflowDef(nodes=[WorkflowNodeDef(id="a")], edges=[WorkflowEdgeDef(source="a", target="a")])
        )
        expect_error(
            WorkflowDef(
                nodes=[WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b")],
                edges=[WorkflowEdgeDef(source="a", target="b"), WorkflowEdgeDef(source="b", target="a")],
            )
        )
        with self.assertRaises(ValueError):
            parse_workflow({"nodes": [{"id": 1}]})

    def test_tools_deduplicated_and_name_kept(self):
        from app.workflows.definition import parse_workflow

        wf = parse_workflow({"nodes": [{"id": "a", "name": "助手", "tools": ["t1", " t1 ", ""]}]})
        self.assertEqual(wf.nodes[0].tools, ["t1"])
        self.assertEqual(wf.nodes[0].name, "助手")
        self.assertEqual(wf.nodes[0].display_name(), "助手")


class TestWorkflowStoreAndBuilder(unittest.TestCase):
    def test_store_roundtrip(self):
        import tempfile
        from pathlib import Path

        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef
        from app.workflows.store import WorkflowStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = WorkflowStore(Path(tmp) / "workflow.json")
            self.assertEqual(store.load().name, "研究与写作多智能体")
            wf = WorkflowDef(
                name="自定义",
                nodes=[WorkflowNodeDef(id="n1", name="起草"), WorkflowNodeDef(id="n2", name="润色")],
                edges=[WorkflowEdgeDef(source="n1", target="n2")],
            )
            store.save(wf.normalized())
            loaded = store.load()
            self.assertEqual(loaded.name, "自定义")
            self.assertEqual([(n.id, n.name) for n in loaded.nodes], [("n1", "起草"), ("n2", "润色")])
            self.assertEqual([(e.source, e.target) for e in loaded.edges], [("n1", "n2")])
            self.assertEqual(store.reset().name, "研究与写作多智能体")

    def test_builder_wires_dag_edges_and_finalize(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import FINALIZE_NODE, build_workflow_from_definition
        from app.workflows.definition import default_workflow

        agent = build_workflow_from_definition(settings, default_workflow(), None, ToolRegistry())
        graph = agent._compiled_graph()
        nodes = graph.get_graph().nodes.keys()
        for name in ("node_researcher", "node_planner", "node_writer", "node_reviewer", FINALIZE_NODE):
            self.assertIn(name, nodes)
        # 单汇点 reviewer 直接作为最终输出节点：只透传它的 token（真实流式）
        self.assertEqual(agent.stream_nodes, {"node_reviewer"})

        edges = {(e.source, e.target) for e in graph.get_graph().edges}
        self.assertIn(("__start__", "node_researcher"), edges)
        self.assertIn(("__start__", "node_planner"), edges)
        self.assertIn(("node_researcher", "node_writer"), edges)
        self.assertIn(("node_planner", "node_writer"), edges)
        self.assertIn(("node_writer", "node_reviewer"), edges)
        self.assertIn(("node_reviewer", FINALIZE_NODE), edges)
        self.assertNotIn(("__start__", "node_writer"), edges)  # 连线由用户决定，不是按阶段固定连线

    def test_builder_supports_multi_sink(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import FINALIZE_NODE, build_workflow_from_definition
        from app.workflows.definition import WorkflowDef, WorkflowNodeDef

        wf = WorkflowDef(
            name="双终点",
            nodes=[WorkflowNodeDef(id="a", name="A"), WorkflowNodeDef(id="b", name="B")],
        )
        agent = build_workflow_from_definition(settings, wf, None, ToolRegistry())
        edges = {(e.source, e.target) for e in agent._compiled_graph().get_graph().edges}
        self.assertIn(("node_a", FINALIZE_NODE), edges)
        self.assertIn(("node_b", FINALIZE_NODE), edges)


class TestConditionalWorkflow(unittest.TestCase):
    def test_conditional_loop_allowed_and_unconditional_cycle_rejected(self):
        from app.workflows.definition import (
            WorkflowDef,
            WorkflowEdgeDef,
            WorkflowNodeDef,
            novel_workflow,
        )

        # 审核不过 → 退回写手（带条件回环）合法
        wf = novel_workflow().normalized()
        self.assertEqual(wf.final_node, "writer")
        self.assertEqual(wf.max_iterations, 3)
        loop_edge = [e for e in wf.edges if e.source == "reviewer"][0]
        self.assertEqual((loop_edge.target, loop_edge.when, loop_edge.value), ("writer", "contains", "VERDICT: REVISE"))

        # 无条件回环仍非法
        bad = WorkflowDef(
            nodes=[WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b")],
            edges=[WorkflowEdgeDef(source="a", target="b"), WorkflowEdgeDef(source="b", target="a")],
        )
        with self.assertRaises(ValueError) as ctx:
            bad.normalized()
        self.assertIn("无条件连线存在环路", str(ctx.exception))

    def test_conditional_edge_validation(self):
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

        base = [WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b"), WorkflowNodeDef(id="c")]

        with self.assertRaises(ValueError):
            WorkflowDef(
                nodes=base,
                edges=[WorkflowEdgeDef(source="a", target="b", when="contains", value="  ")],
            ).normalized()

        with self.assertRaises(ValueError):
            WorkflowDef(
                nodes=base,
                edges=[WorkflowEdgeDef(source="a", target="b", when="regex", value="[")],
            ).normalized()

        # 有条件连线时，无条件默认线最多一条
        with self.assertRaises(ValueError):
            WorkflowDef(
                nodes=base,
                edges=[
                    WorkflowEdgeDef(source="a", target="b", when="contains", value="X"),
                    WorkflowEdgeDef(source="a", target="b"),
                    WorkflowEdgeDef(source="a", target="c"),
                ],
            ).normalized()

    def test_final_node_validation(self):
        from app.workflows.definition import WorkflowDef, WorkflowNodeDef

        with self.assertRaises(ValueError):
            WorkflowDef(nodes=[WorkflowNodeDef(id="a")], final_node="ghost").normalized()
        wf = WorkflowDef(nodes=[WorkflowNodeDef(id="a")], final_node="a").normalized()
        self.assertEqual(wf.final_node, "a")

    def test_layers_ignore_conditional_back_edges(self):
        from app.workflows.definition import novel_workflow

        layers = [[n.id for n in layer] for layer in novel_workflow().layers()]
        self.assertEqual(layers, [["searcher"], ["writer"], ["reviewer"]])

    def test_match_condition(self):
        from app.workflows.builder import match_condition
        from app.workflows.definition import WorkflowEdgeDef

        def edge(when, value):
            return WorkflowEdgeDef(source="a", target="b", when=when, value=value)

        self.assertTrue(match_condition(edge("always", ""), "anything"))
        self.assertTrue(match_condition(edge("contains", "verdict: revise"), "第一行 VERDICT: REVISE\n..."))
        self.assertFalse(match_condition(edge("contains", "VERDICT: REVISE"), "VERDICT: PASS"))
        self.assertTrue(match_condition(edge("not_contains", "REVISE"), "VERDICT: PASS"))
        self.assertTrue(match_condition(edge("regex", r"VERDICT:\s*PASS"), "x\nVERDICT: PASS"))

    def test_router_respects_max_iterations_and_fallback(self):
        from app.workflows.builder import FINALIZE_NODE, _make_router
        from app.workflows.definition import WorkflowEdgeDef, WorkflowNodeDef

        node = WorkflowNodeDef(id="reviewer")
        loop = WorkflowEdgeDef(source="reviewer", target="writer", when="contains", value="REVISE")
        default = WorkflowEdgeDef(source="reviewer", target="publish")
        router = _make_router(node, [loop], default, max_iterations=2)

        # 命中条件 → 回写手
        self.assertEqual(router({"outputs": {"reviewer": "REVISE"}, "visits": {"writer": 1}}), "node_writer")
        # 写手已执行 2 次 → 不回环，走默认连线
        self.assertEqual(router({"outputs": {"reviewer": "REVISE"}, "visits": {"writer": 2}}), "node_publish")
        # 没命中条件 → 默认连线
        self.assertEqual(router({"outputs": {"reviewer": "PASS"}, "visits": {}}), "node_publish")

        # 没有默认连线 → 结束汇总
        router2 = _make_router(node, [loop], None, max_iterations=2)
        self.assertEqual(router2({"outputs": {"reviewer": "PASS"}, "visits": {}}), FINALIZE_NODE)

    def test_novel_template_and_builder_compiles_conditional_graph(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import FINALIZE_NODE, build_workflow_from_definition
        from app.workflows.definition import novel_workflow, template_list

        templates = {t["id"] for t in template_list()}
        self.assertEqual(templates, {"research", "novel", "supervisor"})

        agent = build_workflow_from_definition(settings, novel_workflow(), None, ToolRegistry())
        graph = agent._compiled_graph()
        nodes = graph.get_graph().nodes.keys()
        for name in ("node_searcher", "node_writer", "node_reviewer", FINALIZE_NODE):
            self.assertIn(name, nodes)
        self.assertGreaterEqual(agent.recursion_limit or 0, 25)


    def test_loop_workflow_compiles_with_unconditional_root(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import build_workflow_from_definition
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

        wf = WorkflowDef(
            name="回环",
            max_iterations=2,
            final_node="w",
            nodes=[WorkflowNodeDef(id="w"), WorkflowNodeDef(id="r")],
            edges=[
                WorkflowEdgeDef(source="w", target="r"),
                WorkflowEdgeDef(source="r", target="w", when="contains", value="REVISE"),
            ],
        )
        agent = build_workflow_from_definition(settings, wf, None, ToolRegistry())
        edges = {(e.source, e.target) for e in agent._compiled_graph().get_graph().edges}
        self.assertIn(("__start__", "node_w"), edges)


    def test_extended_conditions(self):
        from app.workflows.conditions import extract_json, match_condition
        from app.workflows.definition import WorkflowEdgeDef

        def edge(when, value):
            return WorkflowEdgeDef(source="a", target="b", when=when, value=value)

        # equals / starts_with / ends_with（都忽略大小写、先 strip）
        self.assertTrue(match_condition(edge("equals", "pass"), "  PASS\n"))
        self.assertFalse(match_condition(edge("equals", "pass"), "PASS!"))
        self.assertTrue(match_condition(edge("starts_with", "verdict"), "VERDICT: PASS"))
        self.assertFalse(match_condition(edge("starts_with", "verdict"), "say VERDICT"))
        self.assertTrue(match_condition(edge("ends_with", "revise"), "结论 REVISE"))
        self.assertFalse(match_condition(edge("ends_with", "revise"), "REVISE 后再说"))

        # JSON：代码块 / 夹杂文字 / 字段路径 / 数组下标 / 布尔与数字
        fenced = '```json\n{"verdict": "PASS", "score": 8, "need_revise": false}\n```'
        self.assertTrue(match_condition(edge("json_equals", "verdict=PASS"), fenced))
        self.assertFalse(match_condition(edge("json_equals", "verdict=REVISE"), fenced))
        self.assertTrue(match_condition(edge("json_equals", "score=8"), fenced))
        self.assertTrue(match_condition(edge("json_equals", "need_revise=false"), fenced))
        self.assertTrue(match_condition(edge("json_equals", "verdict=PASS"), '前言 {"verdict": "PASS"} 后记'))
        self.assertTrue(
            match_condition(edge("json_equals", "items.0.status=ok"), '{"items": [{"status": "ok"}]}')
        )
        self.assertTrue(match_condition(edge("json_exists", "feedback"), '{"verdict": "REVISE", "feedback": "太慢"}'))
        self.assertFalse(match_condition(edge("json_exists", "data.verdict"), '{"verdict": "PASS"}'))
        self.assertTrue(match_condition(edge("json_exists", "data.verdict"), '{"data": {"verdict": "PASS"}}'))
        self.assertFalse(match_condition(edge("json_equals", "verdict=PASS"), "不是 JSON"))
        self.assertIsNone(extract_json("纯文本"))
        self.assertEqual(extract_json(fenced), {"verdict": "PASS", "score": 8, "need_revise": False})

    def test_extended_condition_validation(self):
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

        nodes = [WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b")]
        with self.assertRaises(ValueError) as ctx:  # json_equals 缺 "="
            WorkflowDef(
                nodes=nodes,
                edges=[WorkflowEdgeDef(source="a", target="b", when="json_equals", value="verdict")],
            ).normalized()
        self.assertIn("字段路径=期望值", str(ctx.exception))

        with self.assertRaises(ValueError):  # json_exists 路径非法
            WorkflowDef(
                nodes=nodes,
                edges=[WorkflowEdgeDef(source="a", target="b", when="json_exists", value="..bad")],
            ).normalized()

        ok = WorkflowDef(
            nodes=nodes,
            edges=[
                WorkflowEdgeDef(source="a", target="b", when="json_equals", value="verdict=PASS"),
                WorkflowEdgeDef(source="a", target="b", when="json_exists", value="feedback"),
                WorkflowEdgeDef(source="a", target="b", when="equals", value="PASS"),
            ],
        ).normalized()
        self.assertEqual(len(ok.edges), 3)


class TestWebTools(unittest.TestCase):
    def test_parse_bing_results(self):
        from app.tools.web import parse_bing_results

        page = """
        <ol id="b_results">
          <li class="b_algo" data-id="1">
            <h2><a href="https://example.com/a">示例 &amp; 标题</a></h2>
            <p class="b_lineclamp">这是<b>摘要</b>一。</p>
          </li>
          <li class="b_algo" data-id="2">
            <h2><a href="https://example.com/b">第二条</a></h2>
            <div class="b_caption"><p>摘要二</p></div>
          </li>
        </ol>
        """
        results = parse_bing_results(page)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["url"], "https://example.com/a")
        self.assertEqual(results[0]["title"], "示例 & 标题")
        self.assertEqual(results[0]["snippet"], "这是 摘要 一。")
        self.assertEqual(results[1]["snippet"], "摘要二")

    def test_extract_text(self):
        from app.tools.web import extract_text

        html = "<html><head><style>p{color:red}</style></head><body><h1>标题</h1><p>正文&nbsp;内容</p><script>alert(1)</script><p>第二段</p></body></html>"
        text = extract_text(html)
        self.assertIn("标题", text)
        self.assertIn("正文 内容", text)
        self.assertIn("第二段", text)
        self.assertNotIn("alert", text)
        self.assertNotIn("color:red", text)

    def test_web_tools_registered_shape(self):
        from app.tools.web import make_web_tools

        tools = make_web_tools()
        self.assertEqual([t.name for t in tools], ["web_search", "fetch_webpage"])
        self.assertIn("query", tools[0].args)


class TestWorkflowStarts(unittest.TestCase):
    def test_auto_starts_for_legacy_workflows(self):
        from app.workflows.definition import default_workflow, novel_workflow

        self.assertEqual(default_workflow().normalized().starts, ["researcher", "planner"])
        self.assertEqual(novel_workflow().normalized().starts, ["searcher"])

    def test_explicit_starts_validation(self):
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef, parse_workflow

        nodes = [WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b")]

        # 新节点没连到「开始」也没上游 → 报错（添加节点不再自动连开始）
        with self.assertRaises(ValueError) as ctx:
            WorkflowDef(nodes=nodes, edges=[], starts=["a"]).normalized()
        self.assertIn("没有从「开始」连入", str(ctx.exception))

        # 显式空 starts
        with self.assertRaises(ValueError):
            WorkflowDef(nodes=nodes, edges=[], starts=[]).normalized()

        # 开始连线指向不存在的节点
        with self.assertRaises(ValueError):
            WorkflowDef(nodes=nodes, starts=["ghost"]).normalized()

        # 既从开始连出，又有上游入边 → 冲突
        with self.assertRaises(ValueError) as ctx2:
            WorkflowDef(
                nodes=nodes,
                edges=[WorkflowEdgeDef(source="a", target="b")],
                starts=["a", "b"],
            ).normalized()
        self.assertIn("既从「开始」连出", str(ctx2.exception))

        # 合法：开始 → a、开始 → b（并行起点），b → a 之外再加 b→c 等
        ok = parse_workflow(
            {
                "nodes": [{"id": "a"}, {"id": "b"}, {"id": "c"}],
                "edges": [{"source": "b", "target": "c"}],
                "starts": ["a", "b"],
            }
        )
        self.assertEqual(ok.starts, ["a", "b"])

    def test_canvas_positions_persist(self):
        from app.workflows.definition import parse_workflow

        wf = parse_workflow(
            {
                "nodes": [{"id": "a", "x": 300, "y": 120, "width": 220, "height": 90}],
                "start_x": 10,
                "start_y": 20,
                "start_w": 150,
                "start_h": 80,
            }
        )
        node = wf.nodes[0]
        self.assertEqual((node.x, node.y, node.width, node.height), (300, 120, 220, 90))
        self.assertEqual((wf.start_x, wf.start_y, wf.start_w, wf.start_h), (10, 20, 150, 80))
        self.assertEqual(wf.starts, ["a"])

    def test_builder_uses_explicit_starts(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import build_workflow_from_definition
        from app.workflows.definition import WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

        wf = WorkflowDef(
            name="显式开始",
            nodes=[WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b"), WorkflowNodeDef(id="c")],
            edges=[WorkflowEdgeDef(source="b", target="c")],
            starts=["a", "b"],
        )
        agent = build_workflow_from_definition(settings, wf, None, ToolRegistry())
        edges = {(e.source, e.target) for e in agent._compiled_graph().get_graph().edges}
        self.assertIn(("__start__", "node_a"), edges)
        self.assertIn(("__start__", "node_b"), edges)
        self.assertNotIn(("__start__", "node_c"), edges)
        self.assertIn(("node_b", "node_c"), edges)


class TestWorkflowLibrary(unittest.TestCase):
    def test_library_crud(self):
        import tempfile
        from pathlib import Path

        from app.workflows.definition import WorkflowDef, WorkflowNodeDef
        from app.workflows.store import WorkflowStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = WorkflowStore(Path(tmp) / "workflows.json")
            items = store.items()
            self.assertEqual([i["id"] for i in items], ["research", "novel"])
            self.assertEqual(store.active_id(), "research")
            self.assertEqual(store.load("novel").name, "小说创作（审核回退）")

            new_id, wf = store.create("我的流")
            self.assertEqual(wf.name, "我的流")
            self.assertEqual(wf.starts, [wf.nodes[0].id])
            self.assertIn(new_id, [i["id"] for i in store.items()])

            store.save(WorkflowDef(name="改名流", nodes=[WorkflowNodeDef(id="solo")]), new_id)
            self.assertEqual(store.load(new_id).name, "改名流")
            self.assertEqual(store.active_id(), "research")  # 新建/保存不抢激活

            store.set_active(new_id)
            self.assertEqual(store.active_id(), new_id)
            store.delete(new_id)
            self.assertNotEqual(store.active_id(), new_id)
            with self.assertRaises(ValueError):
                for item in store.items()[1:]:
                    store.delete(item["id"])
                store.delete(store.items()[0]["id"])

    def test_library_migrates_legacy_file(self):
        import json
        import tempfile
        from pathlib import Path

        from app.workflows.store import WorkflowStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            legacy = tmp_path / "workflow.json"
            legacy.write_text(
                json.dumps(
                    {"name": "旧自定义", "nodes": [{"id": "a", "name": "甲"}], "edges": []},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store = WorkflowStore(tmp_path / "workflows.json", legacy_path=legacy)
            ids = [i["id"] for i in store.items()]
            self.assertEqual(ids[:2], ["research", "novel"])  # 内置两套模板都在
            custom = [i for i in ids if i not in ("research", "novel")]
            self.assertEqual(len(custom), 1)  # 旧自定义工作流另存为一条
            self.assertEqual(store.load(custom[0]).name, "旧自定义")
            self.assertEqual(store.active_id(), "research")
            self.assertTrue((tmp_path / "workflows.json").exists())

    def test_reset_keeps_template_kind(self):
        import tempfile
        from pathlib import Path

        from app.workflows.store import WorkflowStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = WorkflowStore(Path(tmp) / "workflows.json")
            self.assertEqual(store.reset("novel").name, "小说创作（审核回退）")
            self.assertEqual(store.reset("research").name, "研究与写作多智能体")

    def test_duplicate_names_rejected(self):
        import tempfile
        from pathlib import Path

        from app.workflows.definition import WorkflowDef, WorkflowNodeDef
        from app.workflows.store import WorkflowStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = WorkflowStore(Path(tmp) / "workflows.json")
            # 新建时与内置重名 → 拒绝
            with self.assertRaises(ValueError) as ctx:
                store.create("研究与写作多智能体")
            self.assertIn("同名工作流", str(ctx.exception))

            new_id, _ = store.create("我的流")
            # 保存时与其它工作流重名 → 拒绝
            with self.assertRaises(ValueError):
                store.save(WorkflowDef(name="小说创作（审核回退）", nodes=[WorkflowNodeDef(id="solo")]), new_id)
            # 保持自己原名可以反复保存
            store.save(WorkflowDef(name="我的流", nodes=[WorkflowNodeDef(id="solo")]), new_id)
            other_id, _ = store.create("另一个")
            with self.assertRaises(ValueError):
                store.save(WorkflowDef(name="我的流", nodes=[WorkflowNodeDef(id="solo")]), other_id)
            # 改名后可保存
            store.save(WorkflowDef(name="另一个改名", nodes=[WorkflowNodeDef(id="solo")]), other_id)
            self.assertEqual(store.load(other_id).name, "另一个改名")
            # 恢复默认时与现有条目重名也要拦截
            with self.assertRaises(ValueError):
                store.reset(other_id)

    def test_controller_picks_workflow_by_id(self):
        from types import SimpleNamespace

        from fastapi import HTTPException

        from app.api.controller import ChatController
        from app.models import ChatRequest, UserRequest

        class _DummyRouter:
            def get(self, name):
                return f"default-{name}"

        state = SimpleNamespace(workflow_agents={"research": "agent-research", "novel": "agent-novel"})
        ctrl = ChatController(_DummyRouter(), state)
        user = UserRequest(content="hi")

        self.assertEqual(
            ctrl._pick_agent(ChatRequest(message="hi", agent="complex", workflow_id="novel"), user),
            "agent-novel",
        )
        self.assertEqual(
            ctrl._pick_agent(ChatRequest(message="hi", agent="complex"), user), "default-complex"
        )
        self.assertEqual(
            ctrl._pick_agent(ChatRequest(message="hi", agent="simple", workflow_id="novel"), user),
            "default-simple",
        )
        with self.assertRaises(HTTPException):
            ctrl._pick_agent(ChatRequest(message="hi", agent="complex", workflow_id="ghost"), user)


class TestFileTools(unittest.TestCase):
    def test_file_tools_sandboxed(self):
        import tempfile
        from pathlib import Path

        from app.tools.file_tools import make_file_tools

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tools = {t.name: t for t in make_file_tools(Path(tmp))}
            self.assertEqual(
                set(tools),
                {
                    "read_file",
                    "write_file",
                    "list_directory",
                    "copy_file",
                    "move_file",
                    "file_delete",
                    "file_search",
                },
            )
            tools["write_file"].invoke({"file_path": "note.txt", "text": "你好 file"})
            self.assertEqual(tools["read_file"].invoke({"file_path": "note.txt"}), "你好 file")
            self.assertIn("note.txt", tools["list_directory"].invoke({"dir_path": "."}))
            self.assertIn("note.txt", tools["file_search"].invoke({"pattern": "*.txt", "dir_path": "."}))
            # 沙箱：越界访问被拒绝
            escaped = str(tools["read_file"].invoke({"file_path": "../outside.txt"}))
            self.assertIn("Access denied", escaped)


class TestSessionStore(unittest.TestCase):
    def test_turn_append_list_get_delete(self):
        import tempfile
        from pathlib import Path

        from app.sessions import SessionStore, make_title

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp))
            self.assertEqual(store.list(), [])
            self.assertIsNone(store.get("nope"))

            data = store.append_turn(
                "abc123",
                user_content="什么是 RAG？\n请解释一下",
                assistant={
                    "content": "RAG 是检索增强生成。",
                    "sources": ["rag_basics"],
                    "events": [{"kind": "node_end", "name": "资料检索员", "output": "全文"}],
                    "error": "",
                },
                agent="complex",
                workflow_id="research",
            )
            self.assertEqual(data["title"], "什么是 RAG？ 请解释一下")
            self.assertEqual(len(data["messages"]), 2)

            items = store.list()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], "abc123")
            self.assertEqual(items[0]["message_count"], 2)
            self.assertIn("检索增强", items[0]["preview"])

            loaded = store.get("abc123")
            self.assertEqual(loaded["messages"][0]["role"], "user")
            self.assertEqual(loaded["messages"][1]["sources"], ["rag_basics"])
            self.assertEqual(loaded["messages"][1]["events"][0]["kind"], "node_end")

            # 第二轮追加，标题不变
            store.append_turn("abc123", user_content="再详细点", assistant={"content": "好的"})
            loaded = store.get("abc123")
            self.assertEqual(len(loaded["messages"]), 4)
            self.assertEqual(loaded["title"], "什么是 RAG？ 请解释一下")

            # 重命名 + 删除
            self.assertEqual(store.rename("abc123", "  RAG 讨论  ")["title"], "RAG 讨论")
            self.assertTrue(store.delete("abc123"))
            self.assertFalse(store.delete("abc123"))
            self.assertIsNone(store.get("abc123"))

            # 非法 id（路径穿越）被拒绝
            self.assertIsNone(store.append_turn("../evil", user_content="x", assistant={"content": "y"}))
            self.assertFalse(store.delete("..\\evil"))
            # 标题截断
            self.assertLessEqual(len(make_title("很长" * 50)), 36)

    def test_session_folders(self):
        import tempfile
        from pathlib import Path

        from app.sessions import SessionStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp))
            store.append_turn("s1", user_content="问题一", assistant={"content": "答一"})
            store.append_turn("s2", user_content="问题二", assistant={"content": "答二"})
            self.assertEqual(store.list_folders(), [])

            f1 = store.create_folder(" 工作 ")
            f2 = store.create_folder("学习")
            self.assertEqual(f1["name"], "工作")
            with self.assertRaises(ValueError):
                store.create_folder("工作")

            store.assign_folder("s1", f1["id"])
            items = {i["id"]: i for i in store.list()}
            self.assertEqual(items["s1"]["folder_id"], f1["id"])
            self.assertEqual(items["s2"]["folder_id"], "")
            folders = {f["id"]: f for f in store.list_folders()}
            self.assertEqual(folders[f1["id"]]["count"], 1)

            self.assertEqual(store.rename_folder(f2["id"], "阅读")["name"], "阅读")
            self.assertEqual(store.folder_of("s1"), f1["id"])

            store.assign_folder("s1", "")
            self.assertEqual(store.folder_of("s1"), "")

            store.assign_folder("s2", f2["id"])
            with self.assertRaises(KeyError):
                store.assign_folder("s2", "fld_missing")

            # 删除文件夹：会话回到未分组，会话本身保留
            store.delete_folder(f2["id"])
            self.assertEqual(store.folder_of("s2"), "")
            self.assertIsNotNone(store.get("s2"))
            with self.assertRaises(KeyError):
                store.delete_folder(f2["id"])

            # 删除会话清理归属
            store.assign_folder("s1", f1["id"])
            store.delete("s1")
            self.assertEqual(store.list_folders()[0]["count"], 0)

            # 关联本地文件夹
            local_dir = Path(tmp) / "project"
            local_dir.mkdir()
            f3 = store.create_folder("项目", str(local_dir))
            self.assertEqual(f3["local_path"], str(local_dir.resolve()))
            with self.assertRaises(ValueError):
                store.create_folder("坏路径", str(Path(tmp) / "nope"))
            with self.assertRaises(ValueError):
                store.create_folder("相对路径", "relative/dir")
            self.assertEqual(store.update_folder(f3["id"], local_path="")["local_path"], "")
            updated = store.update_folder(f3["id"], local_path=str(local_dir))
            self.assertEqual(updated["local_path"], str(local_dir.resolve()))
            listed = {f["id"]: f for f in store.list_folders()}
            self.assertEqual(listed[f3["id"]]["local_path"], str(local_dir.resolve()))
            store.delete_folder(f3["id"])


class TestSecurityAndAccessGuard(unittest.TestCase):
    def test_secret_refs_keep_raw_keys_out_of_workflow_data(self):
        import os
        from unittest.mock import patch

        from app import security
        from app.api.workflow_routes import _protect_secrets
        from app.workflows.definition import ModelConfigDef, SupervisorDef, WorkflowDef, WorkflowNodeDef

        raw = "sk-" + "a" * 24
        with patch.object(security, "save_env", side_effect=lambda updates: os.environ.update(updates)):
            try:
                ref = security.protect_secret(raw)
                self.assertTrue(ref.startswith("@env:"))
                self.assertNotIn(raw, ref)
                self.assertEqual(security.protect_secret(ref), ref)
                self.assertEqual(security.resolve_secret(ref), raw)

                masked = security.redact(f"请求失败 api_key={raw}")
                self.assertNotIn(raw, masked)
                self.assertIn("****", masked)

                wf = WorkflowDef(
                    name="密钥保护",
                    nodes=[WorkflowNodeDef(id="a", model=ModelConfigDef(api_key=raw))],
                    supervisor=SupervisorDef(model=ModelConfigDef(api_key=raw)),
                )
                protected = _protect_secrets(wf)
                self.assertTrue(protected.nodes[0].model.api_key.startswith("@env:"))
                self.assertEqual(protected.supervisor.model.api_key, protected.nodes[0].model.api_key)
                self.assertNotIn(raw, protected.model_dump_json())
            finally:
                for key in [k for k, v in os.environ.items() if k.startswith("PA_WF_KEY_") and v == raw]:
                    os.environ.pop(key, None)

    def test_secret_scanner_flags_plaintext_keys(self):
        import tempfile
        from pathlib import Path

        from app.security import scan_for_secrets

        fake = "sk-" + "b" * 24
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp)
            (base / "leak.py").write_text(f'KEY = "{fake}"\n', encoding="utf-8")
            (base / ".env").write_text(f"KEY={fake}\n", encoding="utf-8")
            findings = scan_for_secrets(base)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["path"], "leak.py")
            self.assertNotIn(fake, findings[0]["match"])

    def test_api_guard_requires_local_client_header_and_same_origin(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.api.app import _install_request_guard

        app = FastAPI()
        _install_request_guard(app)

        @app.post("/api/ping")
        def _ping():
            return {"ok": True}

        client = TestClient(app)
        self.assertEqual(client.post("/api/ping").status_code, 403)
        self.assertEqual(client.post("/api/ping", headers={"X-PA-Client": "1"}).status_code, 200)
        self.assertEqual(
            client.post(
                "/api/ping", headers={"X-PA-Client": "1", "Origin": "http://evil.example"}
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/ping", headers={"X-PA-Client": "1", "Origin": "http://testserver"}
            ).status_code,
            200,
        )

    def test_fs_browse_only_within_allowed_roots(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.api.fs_routes import build_fs_router

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp).resolve()
            allowed = base / "allowed"
            (allowed / "sub").mkdir(parents=True)
            outside = base / "outside"
            outside.mkdir()
            app = FastAPI()
            app.include_router(build_fs_router())
            client = TestClient(app)
            with patch.dict(os.environ, {"PA_FS_ROOTS": str(allowed)}):
                res = client.get("/api/fs/dirs")
                self.assertEqual(res.status_code, 200)
                body = res.json()
                self.assertEqual(Path(body["path"]).resolve(), allowed)
                self.assertEqual([d["name"] for d in body["dirs"]], ["sub"])
                self.assertEqual(body["roots"], [str(allowed)])
                self.assertEqual(body["parent"], "")
                self.assertEqual(
                    client.get("/api/fs/dirs", params={"path": str(allowed)}).status_code, 200
                )
                self.assertEqual(
                    client.get("/api/fs/dirs", params={"path": str(outside)}).status_code, 403
                )

    def test_folder_open_requires_local_path(self):
        import tempfile
        from pathlib import Path

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.api.session_routes import build_session_router
        from app.sessions import SessionStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = SessionStore(Path(tmp) / "sessions")

            class _State:
                pass

            state = _State()
            state.session_store = store
            folder = store.create_folder("无关联")
            app = FastAPI()
            app.include_router(build_session_router(state))
            client = TestClient(app)
            self.assertEqual(
                client.post(f"/api/session-folders/{folder['id']}/open").status_code, 400
            )
            self.assertEqual(client.post("/api/session-folders/fld_missing/open").status_code, 404)


class TestSupervisorWorkflow(unittest.TestCase):
    def test_supervisor_definition_and_compiles(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import FINALIZE_NODE, SUPERVISOR_NODE, build_workflow_from_definition
        from app.workflows.definition import supervisor_workflow

        wf = supervisor_workflow().normalized()
        self.assertEqual(wf.orchestration, "supervisor")
        self.assertEqual(wf.edges, [])
        self.assertGreaterEqual(wf.supervisor.max_steps, 1)

        agent = build_workflow_from_definition(settings, wf, None, ToolRegistry())
        graph = agent._compiled_graph()
        nodes = set(graph.get_graph().nodes.keys())
        for name in (SUPERVISOR_NODE, "node_researcher", "node_analyst", "node_writer", FINALIZE_NODE):
            self.assertIn(name, nodes)
        edges = {(e.source, e.target) for e in graph.get_graph().edges}
        self.assertIn(("__start__", SUPERVISOR_NODE), edges)
        self.assertIn((SUPERVISOR_NODE, "node_researcher"), edges)
        self.assertIn((SUPERVISOR_NODE, FINALIZE_NODE), edges)
        self.assertIn(("node_researcher", SUPERVISOR_NODE), edges)
        self.assertIn((FINALIZE_NODE, "__end__"), edges)
        self.assertEqual(agent.stream_nodes, {FINALIZE_NODE})

    def test_supervisor_parse_decision(self):
        from app.workflows.builder import _parse_supervisor_decision
        from app.workflows.definition import WorkflowNodeDef

        nodes = {"a": WorkflowNodeDef(id="a", name="甲"), "b": WorkflowNodeDef(id="b", name="乙")}
        names = {"a": "甲", "b": "乙"}
        action, worker, task, _ = _parse_supervisor_decision(
            '{"action": "call", "worker": "a", "task": "查资料", "reason": "需要事实"}', nodes, names
        )
        self.assertEqual((action, worker, task), ("call", "a", "查资料"))
        action, worker, _, _ = _parse_supervisor_decision(
            '```json\n{"action": "call", "worker": "乙", "task": "写"}\n```', nodes, names
        )
        self.assertEqual((action, worker), ("call", "b"))
        self.assertEqual(
            _parse_supervisor_decision('{"action": "finish", "reason": "够了"}', nodes, names)[0], "finish"
        )
        self.assertEqual(
            _parse_supervisor_decision('{"action": "call", "worker": "ghost"}', nodes, names)[0], "finish"
        )
        self.assertEqual(_parse_supervisor_decision("not json", nodes, names)[0], "finish")

    def test_supervisor_final_node_stream_selection(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import build_workflow_from_definition
        from app.workflows.definition import WorkflowDef, WorkflowNodeDef

        wf = WorkflowDef(
            name="主管",
            orchestration="supervisor",
            final_node="w",
            nodes=[WorkflowNodeDef(id="w", name="撰写")],
        ).normalized()
        agent = build_workflow_from_definition(settings, wf, None, ToolRegistry())
        self.assertEqual(agent.stream_nodes, {"node_w"})


class TestToolLoopGuard(unittest.TestCase):
    def test_model_call_limit_stops_runaway_tool_loop(self):
        from langchain.agents import create_agent
        from langchain.agents.middleware import ModelCallLimitMiddleware
        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult
        from langchain_core.tools import StructuredTool

        class LoopModel(BaseChatModel):
            calls: list = []

            @property
            def _llm_type(self) -> str:
                return "loop"

            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                self.calls.append(1)
                msg = AIMessage(
                    content="",
                    tool_calls=[{"name": "ping", "args": {}, "id": f"c{len(self.calls)}"}],
                )
                return ChatResult(generations=[ChatGeneration(message=msg)])

        def ping() -> str:
            """ping"""
            return "pong"

        model = LoopModel(calls=[])
        agent = create_agent(
            model=model,
            tools=[StructuredTool.from_function(ping)],
            system_prompt="x",
            middleware=[ModelCallLimitMiddleware(run_limit=3, exit_behavior="end")],
        )
        result = agent.invoke({"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(len(model.calls), 3)  # 不是 create_agent 默认的 9999
        self.assertIn("Model call limits exceeded", str(result["messages"][-1].content))

        # 节点取最终文本时跳过上限提示，保留之前真实产出
        from langchain_core.messages import HumanMessage

        from app.workflows.builder import _last_ai_text

        texts = [AIMessage(content="真实资料整理结果"), AIMessage(content="Model call limits exceeded: run limit (3/3)")]
        self.assertEqual(_last_ai_text([HumanMessage(content="q"), *texts]), "真实资料整理结果")

    def test_builder_tool_node_has_call_limit(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import TOOL_NODE_MODEL_CALL_LIMIT, build_workflow_from_definition
        from app.workflows.definition import novel_workflow

        self.assertLessEqual(TOOL_NODE_MODEL_CALL_LIMIT, 10)
        agent = build_workflow_from_definition(settings, novel_workflow(), None, ToolRegistry())
        graph = agent._compiled_graph()
        self.assertIn("node_searcher", graph.get_graph().nodes)


class TestUsageTracker(unittest.TestCase):
    @staticmethod
    def _result(message):
        from langchain_core.outputs import ChatGeneration, LLMResult

        return LLMResult(generations=[[ChatGeneration(message=message)]])

    def test_extracts_usage_metadata_with_cache_read(self):
        from langchain_core.messages import AIMessage

        from app.models.usage import UsageTracker

        tracker = UsageTracker()
        self.assertEqual(tracker.summary(), {})
        msg = AIMessage(
            content="hi",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
                "input_token_details": {"cache_read": 60},
            },
        )
        tracker.on_llm_end(self._result(msg))
        self.assertEqual(
            tracker.summary(),
            {
                "input_tokens": 100,
                "output_tokens": 20,
                "cache_hit_tokens": 60,
                "cache_miss_tokens": 40,
                "total_tokens": 120,
                "calls": 1,
            },
        )

    def test_extracts_deepseek_raw_cache_fields_and_aggregates(self):
        from langchain_core.messages import AIMessage

        from app.models.usage import UsageTracker

        tracker = UsageTracker()
        # 只有原始 token_usage（无 usage_metadata）：DeepSeek 的 prompt_cache_hit_tokens
        raw = AIMessage(
            content="hi",
            response_metadata={
                "token_usage": {
                    "prompt_tokens": 200,
                    "completion_tokens": 30,
                    "prompt_cache_hit_tokens": 150,
                }
            },
        )
        tracker.on_llm_end(self._result(raw))
        # 第二次调用：usage_metadata 有值但缺 cache_read，用原始字段补
        mixed = AIMessage(
            content="ok",
            usage_metadata={"input_tokens": 50, "output_tokens": 10, "total_tokens": 60},
            response_metadata={"token_usage": {"prompt_cache_hit_tokens": 20}},
        )
        tracker.on_llm_end(self._result(mixed))
        s = tracker.summary()
        self.assertEqual(s["calls"], 2)
        self.assertEqual(s["input_tokens"], 250)
        self.assertEqual(s["output_tokens"], 40)
        self.assertEqual(s["cache_hit_tokens"], 170)
        self.assertEqual(s["cache_miss_tokens"], 80)
        self.assertEqual(s["total_tokens"], 290)

    def test_usage_chunk_and_base_agent_report_usage(self):
        import asyncio
        from typing import TypedDict

        from langchain_core.language_models.chat_models import BaseChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult
        from langgraph.graph import END, START, StateGraph

        from app.agents.base import BaseAgent
        from app.models import ChunkType, StreamChunk, UserRequest

        class FakeLLM(BaseChatModel):
            @property
            def _llm_type(self) -> str:
                return "fake"

            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                msg = AIMessage(
                    content="回答内容",
                    usage_metadata={
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "total_tokens": 120,
                        "input_token_details": {"cache_read": 30},
                    },
                )
                return ChatResult(generations=[ChatGeneration(message=msg)])

        llm = FakeLLM()

        class S(TypedDict, total=False):
            messages: list

        async def node(state):
            reply = await llm.ainvoke([{"role": "user", "content": "hi"}])
            return {"messages": [reply]}

        graph = StateGraph(S)
        graph.add_node("n", node)
        graph.add_edge(START, "n")
        graph.add_edge("n", END)
        compiled = graph.compile()

        class DummyAgent(BaseAgent):
            name = "dummy"

            def _compiled_graph(self):
                return compiled

        chunk = StreamChunk.usage({"total_tokens": 1})
        self.assertEqual(chunk.type, ChunkType.USAGE)

        dummy = DummyAgent()

        async def collect():
            return [c async for c in dummy.astream(UserRequest(content="hi", session_id="u1"))]

        chunks = asyncio.run(collect())
        usage_chunks = [c for c in chunks if c.type == ChunkType.USAGE]
        self.assertEqual(len(usage_chunks), 1)
        self.assertEqual(usage_chunks[-1].metadata["total_tokens"], 120)
        self.assertEqual(usage_chunks[-1].metadata["cache_hit_tokens"], 30)
        self.assertEqual(usage_chunks[-1].metadata["cache_miss_tokens"], 70)
        self.assertTrue(any(c.type == ChunkType.TOKEN and "回答内容" in c.content for c in chunks))

        result = asyncio.run(dummy.ainvoke(UserRequest(content="hi", session_id="u2")))
        self.assertEqual(result.usage["input_tokens"], 100)
        self.assertEqual(result.usage["output_tokens"], 20)
        self.assertEqual(result.to_dict()["usage"]["total_tokens"], 120)


class _FakeEmbedder:
    """固定 4 维语义：猫 / 科幻写作 / 杭州 / 其它。"""

    @staticmethod
    def _vec(text):
        text = str(text or "")
        if "猫" in text:
            return [1.0, 0.0, 0.0, 0.0]
        if any(k in text for k in ("科幻", "小说", "写作")):
            return [0.0, 1.0, 0.0, 0.0]
        if "杭州" in text:
            return [0.0, 0.0, 1.0, 0.0]
        return [0.0, 0.0, 0.0, 1.0]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


class _FakeMemoryModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        from langchain_core.messages import AIMessage

        return AIMessage(content=self.replies.pop(0) if self.replies else "")


class TestMemory(unittest.TestCase):
    def _build_service(self, tmp, model=None, embedder=None, **cfg):
        from pathlib import Path
        from types import SimpleNamespace

        from app.memory import MemoryService, MemoryStore
        from app.sessions import SessionStore

        settings = SimpleNamespace(
            memory_enabled=cfg.get("memory_enabled", True),
            memory_top_k=3,
            memory_min_score=0.3,
            memory_history_turns=1,
            memory_summary_chars=200,
            memory_auto_extract=True,
        )
        sessions = SessionStore(Path(tmp) / "sessions")
        memory = MemoryStore(Path(tmp) / "memory.json")
        service = MemoryService(
            session_store=sessions,
            memory_store=memory,
            embedder=embedder,
            settings=settings,
            model_builder=(lambda: model) if model is not None else None,
        )
        return service, sessions, memory

    def test_memory_store_crud(self):
        import tempfile
        from pathlib import Path

        from app.memory import MemoryStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = MemoryStore(Path(tmp) / "memory.json")
            self.assertEqual(store.get_profile(), "")
            self.assertEqual(store.set_profile("  喜欢简洁回答  "), "喜欢简洁回答")
            self.assertEqual(store.get_profile(), "喜欢简洁回答")

            item = store.add_item("用户偏好科幻小说", kind="preference", importance=5)
            self.assertTrue(item["id"].startswith("mem_"))
            self.assertEqual(store.list_items()[0]["importance"], 5)
            updated = store.update_item(item["id"], {"text": "用户偏好硬科幻", "importance": 4})
            self.assertEqual(updated["text"], "用户偏好硬科幻")
            self.assertEqual(updated["kind"], "preference")
            self.assertIsNone(store.update_item("ghost", {"text": "x"}))
            with self.assertRaises(ValueError):
                store.add_item("   ")
            self.assertTrue(store.delete_item(item["id"]))
            self.assertFalse(store.delete_item(item["id"]))

            kept = store.add_item("记住 A")
            store.touch([kept["id"]])
            store2 = MemoryStore(Path(tmp) / "memory.json")
            self.assertEqual(len(store2.list_items()), 1)
            self.assertTrue(store2.list_items()[0]["last_used_at"])
            self.assertEqual(store2.clear_items(), 1)
            self.assertEqual(store2.list_items(), [])

    def test_build_context_uses_summary_and_long_term_memory(self):
        import asyncio
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            service, sessions, memory = self._build_service(tmp, embedder=_FakeEmbedder())
            memory.set_profile("用户偏好简洁回答")
            memory.add_item("用户喜欢写科幻小说", kind="preference", importance=5)
            session_id = "sess-memory"
            for i in range(1, 4):
                sessions.append_turn(
                    session_id,
                    user_content=f"第{i}问",
                    assistant={
                        "content": f"第{i}答",
                        "sources": [],
                        "events": [],
                        "usage": {},
                        "error": "",
                    },
                )
            sessions.update_summary(session_id, text="早前摘要：用户在写小说", covered=4)

            history, block = asyncio.run(service.build_context(session_id, "帮我写科幻小说", use_long_term=True))
            self.assertEqual([m["content"] for m in history], ["第3问", "第3答"])
            self.assertIn("用户偏好简洁回答", block)
            self.assertIn("早前摘要：用户在写小说", block)
            self.assertIn("用户喜欢写科幻小说", block)
            self.assertIn("记忆上下文", block)

            # 关闭长期记忆：仍保留对话摘要，但不注入画像/长期条目
            _, block_off = asyncio.run(service.build_context(session_id, "帮我写科幻小说", use_long_term=False))
            self.assertIn("早前摘要：用户在写小说", block_off)
            self.assertNotIn("用户偏好简洁回答", block_off)
            self.assertNotIn("用户喜欢写科幻小说", block_off)

    def test_summarize_session_rolls_and_persists(self):
        import asyncio
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            model = _FakeMemoryModel(["用户前两轮在讨论写小说，目标是一篇短篇。"])
            service, sessions, _ = self._build_service(tmp, model=model)
            session_id = "sess-summary"
            for i in range(1, 4):
                sessions.append_turn(
                    session_id,
                    user_content=f"问题{i}",
                    assistant={"content": f"回答{i}", "sources": [], "events": [], "usage": {}, "error": ""},
                )
            # 6 条消息，保留 2 条 → 应把前 4 条压缩为摘要并落盘
            self.assertTrue(asyncio.run(service.summarize_session(session_id)))
            record = sessions.get(session_id)
            self.assertEqual(record["summary"]["covered"], 4)
            self.assertIn("短篇", record["summary"]["text"])
            self.assertEqual(len(model.calls), 1)
            # 已无新的未摘要消息 → 不重复调用模型
            self.assertFalse(asyncio.run(service.summarize_session(session_id)))
            self.assertEqual(len(model.calls), 1)
            # 新会话上下文：历史只剩最近 2 条原文，摘要进上下文块
            history, block = asyncio.run(service.build_context(session_id, "继续", use_long_term=False))
            self.assertEqual([m["content"] for m in history], ["问题3", "回答3"])
            self.assertIn("短篇", block)

    def test_extract_memories_filters_dedupes_and_marks_source(self):
        import asyncio
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            reply = (
                '```json\n['
                '{"kind": "preference", "text": "用户喜欢简洁的中文回答", "importance": 4},'
                '{"kind": "fact", "text": "用户住在杭州", "importance": 4},'
                '{"kind": "fact", "text": "用户是大学生", "importance": 2},'
                '{"kind": "preference", "text": "用户喜欢写科幻小说", "importance": 4},'
                '{"kind": "preference", "text": "用户热爱科幻小说", "importance": 5},'
                '{"kind": "fact", "text": "用户的密码是abc123", "importance": 5}'
                "]\n```"
            )
            model = _FakeMemoryModel([reply])
            service, _, memory = self._build_service(tmp, model=model, embedder=_FakeEmbedder())
            memory.add_item("用户喜欢写科幻小说", kind="preference", importance=5)
            added = asyncio.run(
                service.extract_memories("请记住：我喜欢简洁回答，我住在杭州，我喜欢看科幻小说", "好的，已了解。", "sess-x")
            )
            texts = [it["text"] for it in added]
            self.assertIn("用户喜欢简洁的中文回答", texts)
            self.assertIn("用户住在杭州", texts)
            self.assertEqual(len(added), 2)  # 低重要度 / 重复 / 语义相似 / 敏感 均被过滤
            self.assertTrue(all(it["source"] == "auto" and it["session_id"] == "sess-x" for it in added))
            self.assertNotIn("用户是大学生", texts)
            self.assertNotIn("用户的密码是abc123", texts)
            self.assertNotIn("用户热爱科幻小说", texts)

    def test_after_turn_runs_summary_and_extraction(self):
        import asyncio
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            model = _FakeMemoryModel(
                [
                    "用户讨论了项目背景。",
                    '[{"kind": "preference", "text": "用户偏好简短回答", "importance": 4}]',
                ]
            )
            service, sessions, memory = self._build_service(tmp, model=model)
            session_id = "sess-after"
            for i in range(1, 4):
                sessions.append_turn(
                    session_id,
                    user_content=f"历史问题{i}",
                    assistant={"content": f"历史回答{i}", "sources": [], "events": [], "usage": {}, "error": ""},
                )
            asyncio.run(
                service.after_turn(
                    session_id=session_id,
                    user_text="我喜欢简短的回答，以后都这样",
                    answer="好的，我会保持简短。",
                    use_memory=True,
                )
            )
            self.assertIn("项目背景", sessions.get(session_id)["summary"]["text"])
            self.assertEqual([it["text"] for it in memory.list_items()], ["用户偏好简短回答"])

    def test_request_context_injection(self):
        from langchain_core.messages import AIMessage, HumanMessage

        from app.agents.base import BaseAgent
        from app.agents.simple import SimpleAgent
        from app.models import UserRequest
        from app.workflows.builder import _question

        class DummyAgent(BaseAgent):
            name = "dummy"

            def _compiled_graph(self):
                return None

        request = UserRequest(
            content="新问题",
            history=[{"role": "user", "content": "旧问题"}, {"role": "assistant", "content": "旧回答"}],
            context="记忆块",
        )
        payload = DummyAgent()._build_input(request)
        self.assertEqual([m["content"] for m in payload["messages"]], ["旧问题", "旧回答", "新问题"])
        self.assertEqual(payload["memory_context"], "记忆块")

        # 简单智能体：上下文并入当前问题
        simple = SimpleAgent(model=object())
        data = simple._build_input(request)
        self.assertNotIn("memory_context", data)
        self.assertIn("记忆块", data["messages"][-1]["content"])
        self.assertIn("新问题", data["messages"][-1]["content"])
        self.assertEqual(len(data["messages"]), 3)

        # 工作流取最后一条 human 消息（修复多轮时永远取到第一条的问题）
        state = {
            "messages": [
                HumanMessage(content="第一问"),
                AIMessage(content="第一答"),
                HumanMessage(content="第二问"),
            ]
        }
        self.assertEqual(_question(state), "第二问")

    def test_controller_prepare_request_uses_memory_service(self):
        import asyncio
        from types import SimpleNamespace

        from app.api.controller import ChatController
        from app.models import ChatRequest

        class FakeService:
            async def build_context(self, session_id, query, *, use_long_term=True):
                self.calls = (session_id, query, use_long_term)
                return [{"role": "user", "content": "旧问题"}], f"ctx:{use_long_term}"

        service = FakeService()
        controller = ChatController(object(), SimpleNamespace(memory_service=service))
        request = asyncio.run(
            controller._prepare_request(ChatRequest(message="新问题", session_id="s1", use_memory=False))
        )
        self.assertEqual(request.history, [{"role": "user", "content": "旧问题"}])
        self.assertEqual(request.context, "ctx:False")
        self.assertEqual(request.content, "新问题")
        self.assertFalse(request.use_memory)
        self.assertEqual(service.calls, ("s1", "新问题", False))


class TestProcessChunks(unittest.TestCase):
    def test_process_chunk(self):
        from app.models import ChunkType, StreamChunk

        chunk = StreamChunk.process({"kind": "route", "reason": "条件命中"})
        self.assertEqual(chunk.type, ChunkType.PROCESS)
        self.assertEqual(chunk.metadata["kind"], "route")
        self.assertEqual(chunk.to_dict()["type"], "process")

    def test_request_show_process_default(self):
        from app.models import ChatRequest, UserRequest

        self.assertFalse(ChatRequest(message="hi").show_process)
        self.assertFalse(UserRequest(content="hi").show_process)
        self.assertTrue(ChatRequest(message="hi", show_process=True).show_process)

    def test_chunk_text_fallback(self):
        from app.agents.base import BaseAgent

        text = "abcdefg" * 10
        pieces = list(BaseAgent._chunk_text(text, 24))
        self.assertEqual("".join(pieces), text)
        self.assertTrue(all(len(piece) <= 24 for piece in pieces))
        self.assertGreater(len(pieces), 1)

    def test_tool_metadata_enriched(self):
        from langchain_core.messages import AIMessageChunk, ToolMessage

        from app.models import ChunkType, StreamChunk

        ai = AIMessageChunk(
            content="",
            tool_call_chunks=[
                {
                    "name": "search_knowledge",
                    "args": '{"query": "RAG"}',
                    "id": "1",
                    "index": 0,
                    "type": "tool_call_chunk",
                }
            ],
        )
        chunk = StreamChunk.from_langchain(ai)
        self.assertEqual(chunk.type, ChunkType.TOOL_CALL)
        self.assertEqual(chunk.metadata["tools"], ["search_knowledge"])
        self.assertIn("RAG", chunk.metadata["args"])

        tool_msg = ToolMessage(content="结果", tool_call_id="call_1", name="search_knowledge")
        result = StreamChunk.from_langchain(tool_msg)
        self.assertEqual(result.type, ChunkType.TOOL_RESULT)
        self.assertEqual(result.metadata["name"], "search_knowledge")
        self.assertEqual(result.metadata["tool_call_id"], "call_1")

        # 只有参数分片（无 name）→ tool_args 流程块
        frag = AIMessageChunk(
            content="",
            tool_call_chunks=[
                {
                    "name": None,
                    "args": '{"query": "R',
                    "id": "1",
                    "index": 0,
                    "type": "tool_call_chunk",
                }
            ],
        )
        part = StreamChunk.from_langchain(frag)
        self.assertEqual(part.type, ChunkType.PROCESS)
        self.assertEqual(part.metadata, {"kind": "tool_args", "args": '{"query": "R'})

    def test_stream_nodes_selection(self):
        from app.config import settings
        from app.tools.registry import ToolRegistry
        from app.workflows.builder import build_workflow_from_definition
        from app.workflows.definition import WorkflowDef, WorkflowNodeDef, novel_workflow

        # 多汇点（无 final_node）→ 没有可直接透传的节点，走 BaseAgent 收尾兜底
        multi = WorkflowDef(nodes=[WorkflowNodeDef(id="a"), WorkflowNodeDef(id="b")])
        agent = build_workflow_from_definition(settings, multi, None, ToolRegistry())
        self.assertEqual(agent.stream_nodes, set())

        # final_node 指定 → 只透传该节点的 token
        novel = build_workflow_from_definition(settings, novel_workflow(), None, ToolRegistry())
        self.assertEqual(novel.stream_nodes, {"node_writer"})


if __name__ == "__main__":
    unittest.main()

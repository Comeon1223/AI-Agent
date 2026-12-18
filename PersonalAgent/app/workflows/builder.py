"""把工作流定义（带条件连线）编译成 WorkflowAgent（LangGraph 状态图）。

执行语义完全由图里的连线决定：
- 没有入边的节点 = 起点，从 START 出发（多个起点并行）
- 一条连线 source → target：target 等 source 完成后才执行；
  多条入边 = 等所有上游都完成（LangGraph 汇合语义）；多条出边 = 下游并行
- 带条件的连线：由 source 的产出按 when/value 匹配决定去向（先条件后默认），
  可形成回环（如 审核 REVISE → 退回写手）；同一节点最多执行 max_iterations 次
- 最终回答：final_node 指定节点产出；否则由 finalize 汇总汇点（无出边节点）产出
- 流式：节点函数全部 async（`await model.ainvoke` / `await sub_agent.ainvoke` /
  知识检索 `asyncio.to_thread`）；`stream_nodes` 只放行「最终输出节点」的 token，
  最终回答边生成边推给前端。回环重跑最终节点时推 `answer_reset` 让前端清掉旧稿。
  若最终输出节点带工具（内部 create_agent，token 不带本节点名）或需要合并多个汇点，
  token 无法直接透传，由 BaseAgent 在结束后从最终状态兜底分片推送。
"""

from __future__ import annotations

import asyncio
import json
import logging
import operator
import time
from typing import Annotated, Any, TypedDict

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START
from langgraph.graph.message import add_messages

from ..agents.model_factory import InitChatModel, build_model
from ..agents.workflow import WorkflowAgent
from ..security import resolve_secret
from ..config import Settings
from ..knowledge.knowledge_base import KnowledgeBase
from ..tools.registry import ToolRegistry
from .conditions import match_condition
from .definition import ModelConfigDef, WorkflowDef, WorkflowEdgeDef, WorkflowNodeDef

_logger = logging.getLogger(__name__)

FINALIZE_NODE = "finalize"
SUPERVISOR_NODE = "supervisor"
DEFAULT_NODE_ROLE = "你是一名专业助手，请准确、简洁地完成分配给你的子任务。"
DEFAULT_SUPERVISOR_ROLE = (
    "你是主管智能体，负责把用户任务分派给合适的下属节点执行，并在最后综合各节点的产出给出最终回答。"
)
# 带工具节点（create_agent 子 Agent）的单次运行模型调用上限：防止模型陷入工具循环把上下文越滚越大
TOOL_NODE_MODEL_CALL_LIMIT = 8


def _emit_process(event: dict) -> None:
    """向 LangGraph 的 custom 流写一条执行流程事件。

    只有请求带 show_process=True（stream_mode 含 custom）时前端才收得到；
    其他场景 writer 为空/不可用时静默忽略，不影响执行。
    """
    try:
        from langgraph.config import get_stream_writer

        get_stream_writer()(event)
    except Exception:
        pass


def _preview(value: Any, limit: int = 160) -> str:
    """任意值 → 单行预览（压缩空白 + 截断）。"""
    return " ".join(str(value or "").split())[:limit]


def _short_args(value: Any, limit: int = 200) -> str:
    """工具入参 → 单行短文本（dict/list 用 JSON）。"""
    if isinstance(value, (dict, list)):
        try:
            text = json.dumps(value, ensure_ascii=False)
        except Exception:
            text = str(value)
    else:
        text = str(value or "")
    return _preview(text, limit)


def _merge_outputs(left: dict[str, str] | None, right: dict[str, str] | None) -> dict[str, str]:
    """并行节点同时写 outputs（或 visits）时的合并策略（并发写不同 key 的 reducer）。"""
    return {**(left or {}), **(right or {})}


class MultiAgentState(TypedDict, total=False):
    """多智能体工作流状态。"""

    messages: Annotated[list[Any], add_messages]
    outputs: Annotated[dict[str, str], _merge_outputs]  # node_id -> 节点最新产出
    visits: Annotated[dict[str, int], _merge_outputs]  # node_id -> 已执行次数（回环上限用）
    sources: Annotated[list[str], operator.add]  # 各节点命中的来源 doc_id
    memory_context: str  # 记忆上下文（会话摘要 + 长期记忆），由请求输入带入


class SupervisorState(MultiAgentState, total=False):
    """主管编排状态：主管动态调度下属节点（worker）。"""

    worker_task: str  # 主管下发给当前 worker 的子任务
    next_worker: str  # 主管决策：worker id 或 finish
    supervisor_round: int  # 当前主管决策轮次
    supervisor_log: Annotated[list[dict], operator.add]  # 调度记录 [{worker,name,task,output}]


class _ToolTraceCallback(AsyncCallbackHandler):
    """把子 Agent（create_agent）内部的工具调用/返回转成流程事件。

    注意：回调执行时拿不到节点上下文里的 `get_stream_writer()`，
    所以要在节点函数里先捕获 writer，再作为 `emit` 传进来调用。
    """

    def __init__(self, node_id: str, node_name: str, emit=None) -> None:
        self.node_id = node_id
        self.node_name = node_name
        self._emit = emit or _emit_process
        self._tool_names: dict[Any, str] = {}

    def _send(self, event: dict) -> None:
        try:
            self._emit(event)
        except Exception:
            pass  # writer 不可用（如非 custom 流）时静默忽略

    @staticmethod
    def _tool_name(serialized: Any, kwargs: dict) -> str:
        if isinstance(serialized, dict) and serialized.get("name"):
            return str(serialized["name"])
        return str(kwargs.get("name") or "tool")

    async def on_tool_start(self, serialized, input_str, *, run_id=None, inputs=None, **kwargs):
        name = self._tool_name(serialized, kwargs)
        self._tool_names[run_id] = name
        self._send(
            {
                "kind": "tool_call",
                "node": self.node_id,
                "name": self.node_name,
                "tool": name,
                "args": _short_args(inputs if inputs is not None else input_str),
            }
        )

    async def on_tool_end(self, output, *, run_id=None, **kwargs):
        name = self._tool_names.pop(run_id, kwargs.get("name") or "tool")
        text = getattr(output, "content", output)
        self._send(
            {
                "kind": "tool_result",
                "node": self.node_id,
                "name": self.node_name,
                "tool": name,
                "preview": _preview(text),
                "output": str(text)[:4000],
            }
        )

    async def on_tool_error(self, error, *, run_id=None, **kwargs):
        name = self._tool_names.pop(run_id, kwargs.get("name") or "tool")
        self._send(
            {
                "kind": "tool_error",
                "node": self.node_id,
                "name": self.node_name,
                "tool": name,
                "error": _preview(str(error), 140),
            }
        )


def _question(state: dict) -> str:
    """取当前用户问题（最后一条 human 消息；历史对话作为更早的消息排在其前面）。"""
    messages = state.get("messages") or []
    for message in reversed(messages):
        if getattr(message, "type", "") == "human":
            return str(getattr(message, "content", ""))
    return str(getattr(messages[-1], "content", "")) if messages else ""


def _prior_text(state: dict, pred_ids: list[str], nodes_by_id: dict[str, WorkflowNodeDef]) -> str:
    """拼接前置节点的产出（按连线来源的定义顺序，保证确定性）。"""
    outputs = state.get("outputs") or {}
    parts: list[str] = []
    for node_id in pred_ids:
        text = (outputs.get(node_id) or "").strip()
        if text:
            parts.append(f"【{nodes_by_id[node_id].display_name()}】\n{text}")
    return "\n\n".join(parts)


def _last_ai_text(messages: list[Any]) -> str:
    """取最后一条有文本的 AI 消息（子 Agent 带工具调用时跳过空消息与调用上限提示）。"""
    for message in reversed(messages):
        if getattr(message, "type", "") == "ai":
            content = message.content if isinstance(message.content, str) else str(message.content)
            if content.strip() and not content.startswith("Model call limits exceeded"):
                return content
    return ""


def _build_node_model(model_cfg: ModelConfigDef, cfg: Settings) -> Any:
    """节点自己的模型配置；三项都留空才回落到全局配置。api_key 支持 @env:NAME 引用。"""
    raw_key = model_cfg.api_key.strip()
    resolved_key = resolve_secret(raw_key) if raw_key else ""
    if raw_key.startswith("@env:") and not resolved_key:
        raise ValueError(f"密钥引用无法解析：{raw_key}（请检查 .env 中对应变量是否已配置）")
    if not (model_cfg.model.strip() or model_cfg.base_url.strip() or resolved_key.strip()):
        return build_model(cfg)
    return InitChatModel.from_provider(
        provider="openai",
        model=model_cfg.model.strip() or cfg.llm_model,
        base_url=model_cfg.base_url.strip() or cfg.llm_base_url,
        api_key=resolved_key.strip() or cfg.llm_api_key,
    )


def _build_sub_agent(node_def: WorkflowNodeDef, model: Any, tools: list) -> Any:
    """带工具的节点编译成带回调用上限的 create_agent 子 Agent（无工具返回 None）。"""
    if not tools:
        return None
    from langchain.agents import create_agent
    from langchain.agents.middleware import ModelCallLimitMiddleware

    role = node_def.role.strip() or DEFAULT_NODE_ROLE
    # 关键护栏：create_agent 默认递归上限是 9999 步，模型若反复调工具会烧掉大量 token
    return create_agent(
        model=model,
        tools=tools,
        system_prompt=role,
        middleware=[ModelCallLimitMiddleware(run_limit=TOOL_NODE_MODEL_CALL_LIMIT, exit_behavior="end")],
    )


def _parse_supervisor_decision(
    text: str, nodes_by_id: dict[str, WorkflowNodeDef], names: dict[str, str]
) -> tuple[str, str, str, str]:
    """解析主管决策文本 → (action, worker_id, task, reason)。

    action 为 "call" 或 "finish"；解析失败/未匹配到有效节点时退回 finish。
    worker 支持写节点 id 或节点名称。
    """
    from .conditions import extract_json

    data = extract_json(text or "")
    action = ""
    worker = ""
    task = ""
    reason = ""
    if isinstance(data, dict):
        action = str(data.get("action") or "").strip().lower()
        worker = str(data.get("worker") or "").strip()
        task = str(data.get("task") or "").strip()
        reason = str(data.get("reason") or "").strip()
    if worker and worker not in nodes_by_id:
        for nid, name in names.items():
            if worker == name:
                worker = nid
                break
    if action not in ("call", "finish"):
        action = "call" if worker in nodes_by_id else "finish"
    if action == "call" and worker not in nodes_by_id:
        action = "finish"
        reason = reason or f"未匹配到有效下属节点：{worker or '(空)'}"
    return action, worker, task, reason


def _make_node_fn(
    node_def: WorkflowNodeDef,
    pred_ids: list[str],
    nodes_by_id: dict[str, WorkflowNodeDef],
    model: Any,
    model_name: str,
    sub_agent: Any,
    knowledge: KnowledgeBase | None,
    top_k: int,
):
    """为一个工作流节点生成可执行的 LangGraph 节点函数（每个节点就是一个子智能体）。

    节点函数是 async 的：模型调用走 `ainvoke`，知识检索放到线程里，不阻塞事件循环；
    并行节点在 asyncio 事件循环里并发执行。
    """
    role = node_def.role.strip() or DEFAULT_NODE_ROLE

    async def run(state: dict) -> dict:
        question = _question(state)
        prior = _prior_text(state, pred_ids, nodes_by_id)
        previous = (state.get("outputs") or {}).get(node_def.id, "").strip()
        visits = state.get("visits") or {}
        attempt = int(visits.get(node_def.id, 0)) + 1
        started = time.perf_counter()

        _emit_process(
            {
                "kind": "node_start",
                "node": node_def.id,
                "name": node_def.display_name(),
                "visit": attempt,
                "model": model_name,
                "tools": list(node_def.tools),
                "use_knowledge": bool(node_def.use_knowledge),
            }
        )

        sources: list[str] = []
        knowledge_text = ""
        if node_def.use_knowledge and knowledge is not None:
            chunks = await asyncio.to_thread(knowledge.search, question, top_k)
            if chunks:
                knowledge_text = "\n\n".join(f"[{c.doc_id}] {c.content}" for c in chunks)
                sources = list(dict.fromkeys(c.doc_id for c in chunks))

        memory_context = str(state.get("memory_context") or "").strip()
        user_parts = [f"用户原始任务：\n{question}"]
        if memory_context:
            user_parts.append(f"记忆上下文（来自以往对话与用户长期信息，可能过时；若与用户当前要求冲突，以当前要求为准）：\n{memory_context}")
        worker_task = str(state.get("worker_task") or "").strip()
        if worker_task:
            user_parts.append(f"主管分派给你的子任务：\n{worker_task}")
        if prior:
            user_parts.append(f"前置节点产出：\n{prior}")
        if previous:
            user_parts.append(f"你上一轮的产出（请在此基础上按最新意见优化）：\n{previous}")
        if knowledge_text:
            user_parts.append(f"可参考资料：\n{knowledge_text}")
        user_parts.append("请完成你的子任务，直接输出结果，不要重复任务描述。")
        prompt = "\n\n".join(user_parts)

        try:
            if sub_agent is not None:
                # 选了工具：走一个完整的子 Agent（模型可自主多步调用所选工具）。
                # 回调里拿不到节点的 writer 上下文，先在这里捕获再传给回调。
                writer = None
                try:
                    from langgraph.config import get_stream_writer

                    writer = get_stream_writer()
                except Exception:
                    writer = None
                trace = _ToolTraceCallback(node_def.id, node_def.display_name(), writer)
                result = await sub_agent.ainvoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={
                        "callbacks": [trace],
                        "recursion_limit": TOOL_NODE_MODEL_CALL_LIMIT * 2 + 2,
                    },
                )
                content = _last_ai_text(result.get("messages") or [])
            else:
                reply = await model.ainvoke([SystemMessage(content=role), HumanMessage(content=prompt)])
                content = reply.content if isinstance(reply.content, str) else str(reply.content)
        except Exception as exc:
            _logger.exception("工作流节点执行失败：%s", node_def.display_name())
            raise RuntimeError(f"节点「{node_def.display_name()}」执行失败：{exc}") from exc

        elapsed_ms = round((time.perf_counter() - started) * 1000)
        _emit_process(
            {
                "kind": "node_end",
                "node": node_def.id,
                "name": node_def.display_name(),
                "visit": attempt,
                "model": model_name,
                "chars": len(content),
                "elapsed_ms": elapsed_ms,
                # preview 给紧凑场景兜底；output 是完整产出（前端流程面板要展示全部）
                "preview": _preview(content),
                "output": content,
            }
        )

        update: dict[str, Any] = {
            "outputs": {node_def.id: content},
            "visits": {node_def.id: attempt},
        }
        if sources:
            update["sources"] = sources
        return update

    run.__name__ = f"node_{node_def.id}"
    return run


def _make_router(
    node_def: WorkflowNodeDef,
    conditional_edges: list[WorkflowEdgeDef],
    default_edge: WorkflowEdgeDef | None,
    max_iterations: int,
    names: dict[str, str] | None = None,
    stream_target_id: str | None = None,
):
    """有条件的节点：按条件连线顺序匹配，都不命中走默认连线，没有默认就结束汇总。

    若回环目标正是最终输出节点（前端正在流式显示的节点），额外推一条 answer_reset，
    让前端清掉旧稿、准备接收新稿。
    """
    names = names or {}

    def emit(destination: str, destination_name: str, reason: str) -> None:
        _emit_process(
            {
                "kind": "route",
                "node": node_def.id,
                "name": node_def.display_name(),
                "to": destination,
                "to_name": destination_name,
                "reason": reason,
            }
        )

    def route(state: dict) -> str:
        text = (state.get("outputs") or {}).get(node_def.id, "") or ""
        visits = state.get("visits") or {}
        capped = False  # 条件命中但目标已达最大执行次数（回环被跳过）
        for edge in conditional_edges:
            if not match_condition(edge, text):
                continue
            if int(visits.get(edge.target, 0)) < max_iterations:
                emit(
                    edge.target,
                    names.get(edge.target, edge.target),
                    f"条件命中：{edge.when}({edge.value})",
                )
                if stream_target_id and edge.target == stream_target_id:
                    _emit_process(
                        {
                            "kind": "answer_reset",
                            "node": edge.target,
                            "name": names.get(edge.target, edge.target),
                            "round": int(visits.get(edge.target, 0)) + 1,
                        }
                    )
                return f"node_{edge.target}"
            capped = True
        if default_edge is not None:
            emit(
                default_edge.target,
                names.get(default_edge.target, default_edge.target),
                "默认连线（无条件）",
            )
            return f"node_{default_edge.target}"
        reason = f"达到最大执行次数 {max_iterations}，跳过回环" if capped else "未命中任何条件"
        emit(FINALIZE_NODE, "结束汇总", reason)
        return FINALIZE_NODE

    return route


def build_workflow_from_definition(
    cfg: Settings,
    definition: WorkflowDef,
    knowledge: KnowledgeBase | None,
    registry: ToolRegistry,
) -> WorkflowAgent:
    """按工作流定义编译出 WorkflowAgent：图编排（DAG/条件回环）或主管编排（动态调度）。"""
    wf = definition.normalized()
    if wf.orchestration == "supervisor":
        return _build_supervisor_agent(cfg, wf, knowledge, registry)
    nodes_by_id = {n.id: n for n in wf.nodes}
    names = {n.id: n.display_name() for n in wf.nodes}
    incoming = wf.incoming_map()
    outgoing = wf.outgoing_map()

    # 最终回答来自哪个节点：final_node 优先；否则单汇点时直接取它（便于流式），多汇点靠 finalize 合并
    sink_ids = [n.id for n in wf.nodes if not outgoing[n.id]]
    final_node = wf.final_node
    stream_node_id = final_node or (sink_ids[0] if len(sink_ids) == 1 else "")

    agent = WorkflowAgent(state_schema=MultiAgentState)

    # ---- 节点：每个节点独立模型配置 + 自选工具 + 知识库开关 ----
    for node_def in wf.nodes:
        model = _build_node_model(node_def.model, cfg)
        model_name = node_def.model.model.strip() or cfg.llm_model
        tools = [t for t in (registry.get(name) for name in node_def.tools) if t is not None]
        sub_agent = _build_sub_agent(node_def, model, tools)

        fn = _make_node_fn(
            node_def,
            incoming[node_def.id],
            nodes_by_id,
            model,
            model_name,
            sub_agent,
            knowledge,
            cfg.top_k,
        )
        agent.add_node(f"node_{node_def.id}", fn)

    # ---- 连线：起点从 START 出发；无条件边直连；有条件的走路由；汇点接 finalize ----
    edges_by_source: dict[str, list[WorkflowEdgeDef]] = {n.id: [] for n in wf.nodes}
    for edge in wf.edges:
        edges_by_source[edge.source].append(edge)

    # 起点：固定「开始」节点连出的节点（normalized 已保证 starts 为具体列表；多条=并行起点）
    for node_id in wf.starts or []:
        if node_id in nodes_by_id:
            agent.add_edge(START, f"node_{node_id}")

    for node_def in wf.nodes:
        outgoing_edges = edges_by_source[node_def.id]
        conditional_edges = [e for e in outgoing_edges if e.when != "always"]
        default_edges = [e for e in outgoing_edges if e.when == "always"]

        if conditional_edges:
            router = _make_router(
                node_def,
                conditional_edges,
                default_edges[0] if default_edges else None,
                wf.max_iterations,
                names,
                stream_node_id or None,
            )
            # 只注册该节点真正可能去的目标（自身出边的目标 + finalize 兜底）
            targets = {f"node_{e.target}" for e in outgoing_edges} | {FINALIZE_NODE}
            path_map = {name: name for name in targets}
            agent.add_conditional_edge(f"node_{node_def.id}", router, path_map)
        else:
            for edge in default_edges:
                agent.add_edge(f"node_{node_def.id}", f"node_{edge.target}")

    async def finalize(state: dict) -> dict:
        outputs = state.get("outputs") or {}
        if final_node:
            answer = (outputs.get(final_node) or "").strip()
        else:
            parts: list[str] = []
            for node_id in sink_ids:
                text = (outputs.get(node_id) or "").strip()
                if not text:
                    continue
                if len(sink_ids) == 1:
                    parts.append(text)
                else:
                    parts.append(f"### {nodes_by_id[node_id].display_name()}\n\n{text}")
            answer = "\n\n".join(parts).strip()

        answer = answer or "未能生成结果，请检查工作流节点配置。"
        _emit_process(
            {
                "kind": "finalize",
                "chars": len(answer),
                "preview": _preview(answer, 120),
            }
        )
        return {"messages": [AIMessage(content=answer)], "outputs": {FINALIZE_NODE: answer}}

    agent.add_node(FINALIZE_NODE, finalize)
    for node_id in sink_ids:
        agent.add_edge(f"node_{node_id}", FINALIZE_NODE)
    agent.add_edge(FINALIZE_NODE, END)

    # 只把「最终输出节点」的 token 透传给前端（真正的边生成边推）；
    # 最终节点带工具 / 多汇点合并时没有可透传的 token，由 BaseAgent 收尾兜底分片推送。
    agent.stream_nodes = {f"node_{stream_node_id}"} if stream_node_id else set()
    # 回环会多走几步：把 LangGraph 递归步数上限放宽到按 max_iterations 估算的值
    agent.recursion_limit = max(25, len(wf.nodes) * (wf.max_iterations + 1) + 8)
    return agent


def _format_supervisor_log(log: list[dict], limit: int = 800) -> str:
    """把调度记录拼成给主管看的历史文本（单条产出过长时截断）。"""
    parts: list[str] = []
    for index, entry in enumerate(log, 1):
        name = str(entry.get("name") or entry.get("worker") or "")
        task = str(entry.get("task") or "").strip()
        output = str(entry.get("output") or "").strip()
        if len(output) > limit:
            output = output[:limit] + "…"
        line = f"第{index}步 · {name}"
        if task:
            line += f"\n  子任务：{task}"
        line += f"\n  产出：{output or '（空）'}"
        parts.append(line)
    return "\n".join(parts)


def _build_supervisor_agent(
    cfg: Settings,
    wf: WorkflowDef,
    knowledge: KnowledgeBase | None,
    registry: ToolRegistry,
) -> WorkflowAgent:
    """主管编排：START → 主管 → (下属 worker → 主管)* → 汇总 → END。

    - 主管节点用主管模型决定下一步：调用某个下属节点（附具体子任务）或结束调度；
    - 每个「节点」就是下属 worker，沿用角色/模型/工具/知识库配置，可被多次调用；
    - 最终回答：final_node 指定则取该节点产出；否则由主管综合全部产出生成（真实流式）；
    - 步数上限 max_steps（总调度次数）+ max_iterations（单节点执行次数）双重兜底。
    """
    nodes_by_id = {n.id: n for n in wf.nodes}
    names = {n.id: n.display_name() for n in wf.nodes}
    sup_cfg = wf.supervisor
    sup_model = _build_node_model(sup_cfg.model, cfg)
    sup_model_name = sup_cfg.model.model.strip() or cfg.llm_model
    sup_role = sup_cfg.role.strip() or DEFAULT_SUPERVISOR_ROLE
    max_steps = sup_cfg.max_steps
    max_iterations = wf.max_iterations
    final_node = wf.final_node

    agent = WorkflowAgent(state_schema=SupervisorState)

    # ---- 下属 worker 节点：配置方式与图编排节点完全一致 ----
    for node_def in wf.nodes:
        model = _build_node_model(node_def.model, cfg)
        model_name = node_def.model.model.strip() or cfg.llm_model
        tools = [t for t in (registry.get(name) for name in node_def.tools) if t is not None]
        sub_agent = _build_sub_agent(node_def, model, tools)
        base_fn = _make_node_fn(
            node_def, [], nodes_by_id, model, model_name, sub_agent, knowledge, cfg.top_k
        )

        def make_worker(base, ndef):
            async def run(state: dict) -> dict:
                update = await base(state)
                content = str((update.get("outputs") or {}).get(ndef.id) or "")
                update["supervisor_log"] = [
                    {
                        "worker": ndef.id,
                        "name": ndef.display_name(),
                        "task": str(state.get("worker_task") or "").strip(),
                        "output": content,
                    }
                ]
                return update

            return run

        agent.add_node(f"node_{node_def.id}", make_worker(base_fn, node_def))
        agent.add_edge(f"node_{node_def.id}", SUPERVISOR_NODE)

    workers_brief = "\n".join(
        f"- id={n.id}；名称={n.display_name()}；职责={(n.role.strip() or DEFAULT_NODE_ROLE)[:160]}"
        f"；工具={','.join(n.tools) or '无'}；知识库={'是' if n.use_knowledge else '否'}"
        for n in wf.nodes
    )

    async def supervisor_node(state: dict) -> dict:
        log = list(state.get("supervisor_log") or [])
        round_no = len(log) + 1
        question = _question(state)
        memory_context = str(state.get("memory_context") or "").strip()

        action, worker, task, reason = "finish", "", "", "达到最大调度步数"
        if len(log) < max_steps:
            parts = [f"用户任务：\n{question}"]
            if memory_context:
                parts.append(f"记忆上下文：\n{memory_context}")
            parts.append(f"可用下属节点（worker 只能填其中一个 id）：\n{workers_brief}")
            parts.append(
                "已完成的工作与产出：\n" + (_format_supervisor_log(log) if log else "（暂无）")
            )
            if final_node:
                parts.append(
                    f"最终答案固定取自节点 id={final_node}（{names.get(final_node, final_node)}）的产出；"
                    "请确保该节点完成所需工作。"
                )
            parts.append(
                f"已调度 {len(log)}/{max_steps} 步。请决定下一步：\n"
                "- 还需要下属节点工作：action 填 call，worker 填节点 id，task 写清交给它的具体子任务；\n"
                "- 信息已足够回答：action 填 finish；\n"
                "只输出一个 JSON 对象，不要输出其它文字：\n"
                '{"action": "call" 或 "finish", "worker": "节点 id", "task": "具体子任务", "reason": "一句话原因"}'
            )
            reply = await sup_model.ainvoke(
                [SystemMessage(content=sup_role), HumanMessage(content="\n\n".join(parts))]
            )
            text = reply.content if isinstance(reply.content, str) else str(reply.content)
            action, worker, task, reason = _parse_supervisor_decision(text, nodes_by_id, names)
            if action == "call" and int((state.get("visits") or {}).get(worker, 0)) >= max_iterations:
                action = "finish"
                reason = f"节点「{names.get(worker, worker)}」已达最大执行次数 {max_iterations}"

        if action == "call" and worker in nodes_by_id:
            _emit_process(
                {
                    "kind": "supervisor",
                    "action": "call",
                    "round": round_no,
                    "worker": worker,
                    "worker_name": names.get(worker, worker),
                    "task": task,
                    "reason": reason,
                }
            )
            return {
                "supervisor_round": round_no,
                "next_worker": worker,
                "worker_task": task or f"请完成你职责范围内与用户任务相关的部分。",
            }

        _emit_process(
            {
                "kind": "supervisor",
                "action": "finish",
                "round": round_no,
                "worker": "",
                "worker_name": "",
                "task": "",
                "reason": reason or "主管判断可以汇总",
            }
        )
        return {"supervisor_round": round_no, "next_worker": "finish", "worker_task": ""}

    def super_route(state: dict) -> str:
        nxt = str(state.get("next_worker") or "finish")
        return f"node_{nxt}" if nxt in nodes_by_id else FINALIZE_NODE

    path_map = {f"node_{n.id}": f"node_{n.id}" for n in wf.nodes}
    path_map[FINALIZE_NODE] = FINALIZE_NODE
    agent.add_node(SUPERVISOR_NODE, supervisor_node)
    agent.add_edge(START, SUPERVISOR_NODE)
    agent.add_conditional_edge(SUPERVISOR_NODE, super_route, path_map)

    async def finalize(state: dict) -> dict:
        outputs = state.get("outputs") or {}
        log = list(state.get("supervisor_log") or [])
        if final_node:
            answer = (outputs.get(final_node) or "").strip()
        else:
            answer = ""
            if log:
                user_parts = [f"用户任务：\n{_question(state)}"]
                memory_context = str(state.get("memory_context") or "").strip()
                if memory_context:
                    user_parts.append(f"记忆上下文：\n{memory_context}")
                user_parts.append("以下是各下属节点的产出：\n" + _format_supervisor_log(log, limit=4000))
                user_parts.append("请综合以上产出，直接给出完整、准确的最终回答，不要提及内部调度流程。")
                reply = await sup_model.ainvoke(
                    [SystemMessage(content=sup_role), HumanMessage(content="\n\n".join(user_parts))]
                )
                answer = reply.content if isinstance(reply.content, str) else str(reply.content)

        answer = (answer or "").strip() or "未能生成结果，请检查工作流节点配置。"
        _emit_process(
            {
                "kind": "finalize",
                "chars": len(answer),
                "preview": _preview(answer, 120),
            }
        )
        return {"messages": [AIMessage(content=answer)], "outputs": {FINALIZE_NODE: answer}}

    agent.add_node(FINALIZE_NODE, finalize)
    agent.add_edge(FINALIZE_NODE, END)
    # 主管决策不流式透出；final_node 指定时只透传该节点，否则主管汇总节点边生成边推
    agent.stream_nodes = {f"node_{final_node}"} if final_node else {FINALIZE_NODE}
    agent.recursion_limit = max(25, max_steps * 2 + len(wf.nodes) + 8)
    return agent

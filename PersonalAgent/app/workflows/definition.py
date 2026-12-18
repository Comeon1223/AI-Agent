"""多智能体工作流定义：节点（用户命名） + 用户自己画的连线（支持条件回环）。

- 每个节点都是完整的子智能体：自己的名字、角色设定、模型配置、工具（可多选）、
  是否使用知识库（留空的模型项回落到全局 .env 配置）
- 连线由用户添加：source → target 表示「target 等 source 完成后执行」
  - 无条件（when="always"）：普通的先后/并行关系
  - 带条件（contains / not_contains / regex）：按 source 的产出匹配决定去向，
    可形成「审核不过 → 退回上游重做」的回环
- 无条件连线不能成环；带条件的回环由 `max_iterations`（节点最多执行次数）兜底
- 最终回答：`final_node` 指定取哪个节点的产出；为空时汇总汇点（无出边节点）产出
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_JSON_PATH_RE = re.compile(r"^[A-Za-z_][\w-]*(\.[A-Za-z_][\w-]*)*$")
_RESERVED = {"start", "end", "finalize"}


class ModelConfigDef(BaseModel):
    """节点的模型配置；任一项留空 = 沿用全局 .env 配置。"""

    model: str = ""
    base_url: str = ""
    api_key: str = ""


class SupervisorDef(BaseModel):
    """主管智能体配置：由主管按任务动态调度下属节点（无需连线）。"""

    role: str = ""  # 主管角色设定（system prompt）；留空用默认
    model: ModelConfigDef = Field(default_factory=ModelConfigDef)  # 主管模型；留空回落全局 .env
    max_steps: int = Field(default=6, ge=1, le=20)  # 最多调度多少步（防止无限循环）


class WorkflowNodeDef(BaseModel):
    """工作流中的一个节点（一个子智能体）。"""

    id: str
    name: str = ""  # 用户给节点起的名字（不填则用 id）
    role: str = ""  # 角色设定（system prompt）
    model: ModelConfigDef = Field(default_factory=ModelConfigDef)
    tools: list[str] = Field(default_factory=list)  # 可多选工具（registry 里的名字）
    use_knowledge: bool = False  # 是否附带知识库检索
    width: int = Field(default=0, ge=0, le=1200)  # 前端画布节点宽度（0 = 默认）
    height: int = Field(default=0, ge=0, le=800)  # 前端画布节点高度（0 = 默认）
    x: int = Field(default=-1, ge=-1, le=20000)  # 画布坐标（-1 = 自动排版）
    y: int = Field(default=-1, ge=-1, le=20000)

    def display_name(self) -> str:
        return (self.name or "").strip() or self.id


class WorkflowEdgeDef(BaseModel):
    """一条有向连线：source → target，可带条件。

    when:
    - always        无条件（默认路径）
    - contains      产出包含 value（忽略大小写）
    - not_contains  产出不包含 value（忽略大小写）
    - regex         产出匹配正则 value（忽略大小写）
    - equals        整段产出（去首尾空白）等于 value（忽略大小写）
    - starts_with   整段产出（去首尾空白）以 value 开头（忽略大小写）
    - ends_with     整段产出（去首尾空白）以 value 结尾（忽略大小写）
    - json_equals   产出里的 JSON 某字段等于期望值；value 写成「路径=期望值」（如 verdict=PASS）
    - json_exists   产出里的 JSON 存在某字段；value 写成「路径」（如 data.verdict）
    """

    source: str
    target: str
    when: Literal[
        "always",
        "contains",
        "not_contains",
        "regex",
        "equals",
        "starts_with",
        "ends_with",
        "json_equals",
        "json_exists",
    ] = "always"
    value: str = ""


class WorkflowDef(BaseModel):
    """一整套多智能体工作流。

    orchestration:
    - graph       图编排：用户用连线决定节点先后/并行/条件回环（默认）
    - supervisor  主管编排：主管智能体按任务动态挑选节点下发子任务并汇总（无需连线）
    """

    name: str = "多智能体工作流"
    orchestration: Literal["graph", "supervisor"] = "graph"
    supervisor: SupervisorDef = Field(default_factory=SupervisorDef)
    nodes: list[WorkflowNodeDef] = Field(default_factory=list)
    edges: list[WorkflowEdgeDef] = Field(default_factory=list)
    starts: list[str] | None = None  # 从固定「开始」节点直接连出的节点；None = 兼容旧数据，自动取无无条件入边的节点
    start_x: int = Field(default=-1, ge=-1, le=20000)  # 「开始」框画布位置/大小（-1=自动，0=默认尺寸）
    start_y: int = Field(default=-1, ge=-1, le=20000)
    start_w: int = Field(default=0, ge=0, le=600)
    start_h: int = Field(default=0, ge=0, le=400)
    final_node: str = ""  # 最终回答取哪个节点的产出；为空 = 汇总汇点
    max_iterations: int = Field(default=3, ge=1, le=10)  # 单个节点最多执行次数（回环上限）

    def normalized(self) -> "WorkflowDef":
        """校验并规范化：节点、连线端点/条件、默认连线数量、无条件环检测。"""
        if not self.nodes:
            raise ValueError("工作流至少需要一个节点")

        issues: list[str] = []
        seen: set[str] = set()
        cleaned: list[WorkflowNodeDef] = []
        for node in self.nodes:
            nid = node.id.strip()
            if not _ID_RE.match(nid) or nid.lower() in _RESERVED:
                issues.append(f"节点 id 不合法：{nid or '(空)'}（字母/数字/下划线，且不能是保留字）")
            if nid in seen:
                issues.append(f"节点 id 重复：{nid}")
            seen.add(nid)

            tools = [t.strip() for t in node.tools if t and t.strip()]
            tools = list(dict.fromkeys(tools))
            cleaned.append(
                node.model_copy(
                    update={
                        "id": nid,
                        "name": (node.name or "").strip() or nid,
                        "tools": tools,
                        "model": node.model or ModelConfigDef(),
                    }
                )
            )

        edges: list[WorkflowEdgeDef] = []
        edge_seen: set[tuple[str, str, str, str]] = set()
        for edge in self.edges:
            source = edge.source.strip()
            target = edge.target.strip()
            when = edge.when
            value = (edge.value or "").strip()

            if source not in seen:
                issues.append(f"连线起点不存在：{source or '(空)'}")
            if target not in seen:
                issues.append(f"连线终点不存在：{target or '(空)'}")
            if source == target:
                issues.append(f"节点不能连向自己：{source}")

            if when != "always":
                if not value:
                    issues.append(f"连线 {source} → {target} 设置了条件（{when}），条件值不能为空")
                elif when == "regex":
                    try:
                        re.compile(value)
                    except re.error as exc:
                        issues.append(f"连线 {source} → {target} 的正则无效：{exc}")
                elif when == "json_exists":
                    if not _JSON_PATH_RE.match(value):
                        issues.append(
                            f"连线 {source} → {target} 的 JSON 字段路径不合法：{value}（如 verdict 或 data.verdict）"
                        )
                elif when == "json_equals":
                    path, sep, expected = value.partition("=")
                    if not sep or not path.strip():
                        issues.append(
                            f"连线 {source} → {target} 的 JSON 条件需写成「字段路径=期望值」，如 verdict=PASS"
                        )
                    elif not _JSON_PATH_RE.match(path.strip()):
                        issues.append(
                            f"连线 {source} → {target} 的 JSON 字段路径不合法：{path.strip()}"
                        )
            else:
                value = ""

            key = (source, target, when, value)
            if key in edge_seen:
                continue
            edge_seen.add(key)
            edges.append(WorkflowEdgeDef(source=source, target=target, when=when, value=value))

        final_node = (self.final_node or "").strip()
        if final_node and final_node not in seen:
            issues.append(f"最终输出来源不存在：{final_node}")

        # 主管编排：节点是下属 worker，连线不参与执行（保留数据但跳过图结构校验）
        is_graph = self.orchestration == "graph"

        if not issues and is_graph:
            # 同一节点既有条件连线又有无条件连线时，无条件连线只作为「都不匹配时的默认路径」，只能一条
            always_count: dict[str, int] = {}
            conditional_sources: set[str] = set()
            for edge in edges:
                if edge.when == "always":
                    always_count[edge.source] = always_count.get(edge.source, 0) + 1
                else:
                    conditional_sources.add(edge.source)
            for source in conditional_sources:
                if always_count.get(source, 0) > 1:
                    issues.append(
                        f"节点「{source}」有带条件的连线时，只能有一条无条件默认连线（如需并行请把连线都设为无条件）"
                    )

        if not issues and is_graph:
            # 无条件连线不能成环（回环必须是带条件的连线）
            indegree = {nid: 0 for nid in seen}
            succ: dict[str, list[str]] = {nid: [] for nid in seen}
            for edge in edges:
                if edge.when != "always":
                    continue
                indegree[edge.target] += 1
                succ[edge.source].append(edge.target)

            queue = [nid for nid, deg in indegree.items() if deg == 0]
            visited = 0
            while queue:
                current = queue.pop()
                visited += 1
                for nxt in succ[current]:
                    indegree[nxt] -= 1
                    if indegree[nxt] == 0:
                        queue.append(nxt)
            if visited < len(seen):
                cycle_nodes = "、".join(nid for nid, deg in indegree.items() if deg > 0)
                issues.append(f"无条件连线存在环路：{cycle_nodes}（形成回环的连线必须设置条件）")

        starts: list[str] = []
        if not issues and not is_graph:
            # 主管编排不依赖开始连线：保留有效 starts，仅用于切回图编排时参考
            for raw in self.starts or []:
                sid = str(raw or "").strip()
                if sid in seen and sid not in starts:
                    starts.append(sid)
        if not issues and is_graph:
            # 开始节点连线：显式 starts（新数据）或自动取没有无条件入边的节点（旧数据兼容）
            uncond_in: dict[str, int] = {nid: 0 for nid in seen}
            for edge in edges:
                if edge.when == "always":
                    uncond_in[edge.target] += 1

            if self.starts is None:
                starts = [n.id for n in cleaned if uncond_in[n.id] == 0]
            else:
                for raw in self.starts:
                    sid = str(raw or "").strip()
                    if not sid:
                        continue
                    if sid not in seen:
                        issues.append(f"「开始」连线的节点不存在：{sid}")
                    elif sid not in starts:
                        starts.append(sid)
                if not issues:
                    for sid in starts:
                        if uncond_in[sid] > 0:
                            issues.append(
                                f"节点「{sid}」既从「开始」连出，又有上游节点连入；请二选一"
                            )
                if not issues:
                    # 从开始出发，沿所有连线必须能到达每个节点
                    succ_all: dict[str, list[str]] = {nid: [] for nid in seen}
                    for edge in edges:
                        succ_all[edge.source].append(edge.target)
                    reached = set(starts)
                    stack = list(starts)
                    while stack:
                        cur = stack.pop()
                        for nxt in succ_all[cur]:
                            if nxt not in reached:
                                reached.add(nxt)
                                stack.append(nxt)
                    unreachable = [nid for nid in seen if nid not in reached]
                    if unreachable:
                        issues.append(
                            "这些节点没有从「开始」连入（也没有上游）：" + "、".join(unreachable)
                        )

        if issues:
            raise ValueError("；".join(issues))

        return WorkflowDef(
            name=(self.name or "").strip() or "多智能体工作流",
            orchestration=self.orchestration,
            supervisor=self.supervisor,
            nodes=cleaned,
            edges=edges,
            starts=starts,
            start_x=self.start_x,
            start_y=self.start_y,
            start_w=self.start_w,
            start_h=self.start_h,
            final_node=final_node,
            max_iterations=self.max_iterations,
        )

    # ---------- 图结构辅助 ----------
    def outgoing_map(self) -> dict[str, list[str]]:
        norm = self.normalized()
        result: dict[str, list[str]] = {n.id: [] for n in norm.nodes}
        for edge in norm.edges:
            result[edge.source].append(edge.target)
        return result

    def incoming_map(self) -> dict[str, list[str]]:
        norm = self.normalized()
        result: dict[str, list[str]] = {n.id: [] for n in norm.nodes}
        for edge in norm.edges:
            result[edge.target].append(edge.source)
        return result

    def sinks(self) -> list[WorkflowNodeDef]:
        """汇点（没有任何出边的节点）。"""
        outgoing = self.outgoing_map()
        return [n for n in self.normalized().nodes if not outgoing[n.id]]

    def layers(self) -> list[list[WorkflowNodeDef]]:
        """按无条件连线做最长路径分层（仅用于展示「哪些节点可并行」，忽略条件回边）。"""
        norm = self.normalized()
        indegree = {n.id: 0 for n in norm.nodes}
        succ: dict[str, list[str]] = {n.id: [] for n in norm.nodes}
        for edge in norm.edges:
            if edge.when != "always":
                continue
            indegree[edge.target] += 1
            succ[edge.source].append(edge.target)

        level = {n.id: 0 for n in norm.nodes}
        queue = [n.id for n in norm.nodes if indegree[n.id] == 0]
        while queue:
            current = queue.pop(0)
            for nxt in succ[current]:
                level[nxt] = max(level[nxt], level[current] + 1)
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        count = max(level.values()) + 1 if level else 0
        grouped: list[list[WorkflowNodeDef]] = [[] for _ in range(count)]
        for node in norm.nodes:
            grouped[level[node.id]].append(node)
        return grouped


def default_workflow() -> WorkflowDef:
    """默认工作流：

    资料检索员  思路拆解师   （两个起点并行）
          \\      /
          内容撰写者          （等两位都完成）
              |
          审校编辑            （串行）
    """
    return WorkflowDef(
        name="研究与写作多智能体",
        nodes=[
            WorkflowNodeDef(
                id="researcher",
                name="资料检索员",
                role="你是资料检索员。基于提供的参考资料，整理出与问题最相关的事实与要点。",
                use_knowledge=True,
            ),
            WorkflowNodeDef(
                id="planner",
                name="思路拆解师",
                role="你是任务分析专家。根据用户问题，拆解出回答需要覆盖的关键要点清单，简洁输出。",
            ),
            WorkflowNodeDef(
                id="writer",
                name="内容撰写者",
                role="你是资深内容撰写者。结合前置节点的资料与要点，写出结构清晰、准确的回答。",
                use_knowledge=True,
            ),
            WorkflowNodeDef(
                id="reviewer",
                name="审校编辑",
                role="你是严格的审校编辑。检查事实与逻辑，修正表达，直接输出最终答案，不要提及内部流程。",
            ),
        ],
        edges=[
            WorkflowEdgeDef(source="researcher", target="writer"),
            WorkflowEdgeDef(source="planner", target="writer"),
            WorkflowEdgeDef(source="writer", target="reviewer"),
        ],
    )


def novel_workflow() -> WorkflowDef:
    """小说创作：联网搜集素材 → 编写小说 → 审核；审核不通过退回编写者（有次数上限）。"""
    return WorkflowDef(
        name="小说创作（审核回退）",
        max_iterations=3,
        final_node="writer",
        nodes=[
            WorkflowNodeDef(
                id="searcher",
                name="资料搜集员",
                role="你是资料搜集员。围绕用户的小说题材，先联网搜索相关网页并打开阅读，"
                "再整理出可用的素材（时代背景、人物原型、专业细节、氛围意象等），分点列出。",
                tools=["web_search", "fetch_webpage"],
            ),
            WorkflowNodeDef(
                id="writer",
                name="小说编写者",
                role="你是小说作者。借助资料与（如有）审核意见写出小说文本；"
                "若有审核意见，逐条修改后输出本轮完整小说，不要提及流程。",
            ),
            WorkflowNodeDef(
                id="reviewer",
                name="审核编辑",
                role="你是严格的审核编辑。检查小说是否切题、逻辑自洽、文笔达标。"
                "第一行必须只写 `VERDICT: PASS` 或 `VERDICT: REVISE`；"
                "若 REVISE，从第二行起写具体修改意见；PASS 时可简短说明优点。",
            ),
        ],
        edges=[
            WorkflowEdgeDef(source="searcher", target="writer"),
            WorkflowEdgeDef(source="writer", target="reviewer"),
            WorkflowEdgeDef(source="reviewer", target="writer", when="contains", value="VERDICT: REVISE"),
        ],
    )


def supervisor_workflow() -> WorkflowDef:
    """主管编排示例：主管按任务动态挑选下属节点下发子任务，无需连线。"""
    return WorkflowDef(
        name="主管调度（自动编排）",
        orchestration="supervisor",
        supervisor=SupervisorDef(
            role="你是主管智能体。先判断用户任务需要哪些能力，再依次分派给最合适的下属节点；"
            "下属完成后检查产出是否足够，不够就继续派工，足够后汇总产出给出最终回答。",
            max_steps=6,
        ),
        nodes=[
            WorkflowNodeDef(
                id="researcher",
                name="资料检索员",
                role="你是资料检索员。围绕分派给你的子任务，检索知识库并整理出与任务最相关的事实与要点。",
                use_knowledge=True,
            ),
            WorkflowNodeDef(
                id="analyst",
                name="分析专家",
                role="你是分析专家。基于已有资料和产出，梳理论点、比较异同、给出清晰的判断与依据。",
            ),
            WorkflowNodeDef(
                id="writer",
                name="撰写员",
                role="你是资深撰稿人。把已有资料与分析结果整理成结构清晰、准确易读的最终文稿。",
            ),
        ],
    )


def template_list() -> list[dict]:
    """内置工作流模板（前端「载入模板」用）。"""
    return [
        {
            "id": "research",
            "title": "研究与写作（默认）",
            "description": "资料检索员 + 思路拆解师并行 → 内容撰写者 → 审校编辑",
            "workflow": default_workflow().normalized().model_dump(),
        },
        {
            "id": "novel",
            "title": "小说创作（审核回退）",
            "description": "资料搜集(联网搜索) → 小说编写者 → 审核编辑；不通过退回重写（上限 max_iterations）",
            "workflow": novel_workflow().normalized().model_dump(),
        },
        {
            "id": "supervisor",
            "title": "主管调度（自动编排）",
            "description": "主管智能体按任务自动选择下属节点并下发子任务，最后汇总回答（无需连线）",
            "workflow": supervisor_workflow().normalized().model_dump(),
        },
    ]


def parse_workflow(data: dict) -> WorkflowDef:
    """从请求 JSON 解析并规范化；失败抛 ValueError（带可读原因）。"""
    try:
        raw = WorkflowDef.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValueError(f"工作流定义不合法：{first.get('msg', 'invalid')}") from exc
    return raw.normalized()

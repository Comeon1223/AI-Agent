# PersonalAgent

个人智能体系统。按任务复杂度分流：
- **简单任务** → LangChain `create_agent` 线性链（`SimpleAgent`）
- **复杂任务** → LangGraph `StateGraph` 自定义工作流（`WorkflowAgent`）

两者共享同一套知识库与 MCP 工具；简单任务的工具也可以作为复杂任务的节点复用。

设计文档见 `uml/`：用例图 `01-usecase.puml`、类图 `02-class.puml`、时序图 `03-sequence.puml`。

---

## 目录结构

```
app/
├── config.py                 Settings（只从环境变量读）
├── main.py                   入口：serve / ingest / ask
├── models/                   数据契约
│   ├── request.py            ChatRequest, UserRequest, Complexity
│   ├── result.py             AgentResult
│   └── chunk.py              StreamChunk, ChunkType, from_langchain()
├── agents/                   Agent 层
│   ├── base.py               BaseAgent（invoke/stream/ainvoke/astream）
│   ├── simple.py             SimpleAgent（LangChain create_agent）
│   ├── workflow.py           WorkflowAgent（LangGraph StateGraph）
│   ├── supervisor.py         SupervisorAgent（多智能体扩展）
│   ├── model_factory.py      InitChatModel 模型工厂
│   ├── factory.py            组装函数
│   └── state.py              AgentState 定义
├── routing/
│   └── router.py             AgentRouter：按复杂度分流
├── knowledge/                知识库层
│   ├── base.py               BaseLoader / BaseSplitter / BaseEmbedding / VectorStore 接口
│   ├── loader.py             TextLoader（.md/.txt/.pdf）
│   ├── splitter.py           ParagraphSplitter（段落切分 + 句末断点 + 重叠）
│   ├── embedding.py          BGEEmbedding
│   ├── chroma_store.py       ChromaStore
│   ├── knowledge_base.py     KnowledgeBase（门面：ingest / search）
│   └── models.py             Document / Chunk / SearchHit
├── tools/                    工具层
│   ├── registry.py           ToolRegistry（as_tools / as_graph_nodes）
│   ├── mcp_client.py         MCPClient + ToolDef
│   ├── mcp_runtime.py        MCPRuntime（单连接封装：连接/注册工具/关闭）
│   ├── mcp_servers.py        MCPServerStore（多服务配置 storage/mcp_servers.json）
│   ├── mcp_manager.py        MCPManager（多服务独立连接/断开/重名隔离）
│   ├── transport.py          MCPTransport → Stdio / SSE / StreamableHttp
│   ├── result.py             ToolResult
│   └── builtin.py            make_knowledge_search_tool
├── nodes/                    工作流节点层
│   ├── base.py               WorkflowNode
│   ├── tool_node.py          ToolNode
│   ├── agent_node.py         AgentNode
│   └── subgraph_node.py      SubgraphNode
├── sessions/                 对话会话持久化
│   └── store.py              SessionStore（storage/sessions/<id>.json；含滚动摘要字段 summary）
├── memory/                   对话记忆（滚动摘要 + 长期记忆）
│   ├── store.py              MemoryStore（storage/memory.json：画像 + 记忆条目）
│   └── service.py            MemoryService（上下文组装/滚动摘要/语义检索/自动抽取）
├── workflows/                多智能体工作流（复杂智能体）
│   ├── definition.py         WorkflowDef / WorkflowNodeDef（stage 串行/并行）
│   ├── store.py              WorkflowStore（多工作流库 storage/workflows.json）
│   └── builder.py            build_workflow_from_definition → WorkflowAgent
├── middleware/               中间件层
│   ├── base.py               AgentMiddleware
│   ├── summarization.py      SummarizationMiddleware
│   ├── human_in_the_loop.py  HumanInTheLoopMiddleware
│   └── retry.py              RetryMiddleware
└── api/
    ├── controller.py         ChatController（SSE 编码；结束后保存本轮问答）
    ├── session_routes.py     会话历史管理（GET/PATCH/DELETE /api/sessions）
    ├── memory_routes.py      长期记忆管理（画像/条目 CRUD/语义搜索）
    ├── workflow_routes.py    工作流管理（GET/PUT/reset）
    ├── knowledge_routes.py / tools_routes.py / mcp_routes.py / config_routes.py
    └── app.py                create_app()

frontend/                      Vue 3 + Vite + Element Plus
└── src/views/                 ChatView / WorkflowView / KnowledgeView / ToolsView / McpView / MemoryView / ConfigView
```

## 类图 → 代码对照

| 类图里的类 | 代码位置 |
|---|---|
| `ChatController` | `app/api/controller.py` |
| `ChatRequest` / `UserRequest` / `Complexity` | `app/models/request.py` |
| `StreamChunk` / `ChunkType` | `app/models/chunk.py` |
| `AgentResult` | `app/models/result.py` |
| `BaseAgent` | `app/agents/base.py` |
| `SimpleAgent` / `WorkflowAgent` / `SupervisorAgent` | `app/agents/simple.py` / `workflow.py` / `supervisor.py` |
| `AgentRouter` | `app/routing/router.py` |
| `KnowledgeBase` | `app/knowledge/knowledge_base.py` |
| `BaseEmbedding` / `BGEEmbedding` | `app/knowledge/embedding.py` |
| `VectorStore` / `ChromaStore` | `app/knowledge/chroma_store.py` |
| `BaseSplitter` / `ParagraphSplitter` | `app/knowledge/splitter.py` |
| `BaseLoader` / `TextLoader` | `app/knowledge/loader.py` |
| `ToolRegistry` | `app/tools/registry.py` |
| `MCPClient` / `ToolDef` | `app/tools/mcp_client.py` |
| `MCPTransport` / `StdioTransport` / `SseTransport` / `StreamableHttpTransport` | `app/tools/transport.py` |
| `ToolResult` | `app/tools/result.py` |
| `WorkflowNode` / `ToolNode` / `AgentNode` / `SubgraphNode` | `app/nodes/*.py` |
| `AgentMiddleware` / `SummarizationMiddleware` / `HumanInTheLoopMiddleware` / `RetryMiddleware` | `app/middleware/*.py` |

## 快速开始

配置全部在 `.env`（模型 / 知识库 / MCP / 服务），无需再复制模板。
依赖已装在 `.venv/`（Python 3.13.15，已验证）。

```powershell
# 1. 文档入库
.\.venv\Scripts\python.exe -m app.main ingest data

# 2. 启动服务
.\.venv\Scripts\python.exe -m app.main serve
# → 浏览器打开 http://127.0.0.1:8000（Vue 前端已构建在 frontend/dist）
```

需要重装依赖时：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

或用 uvicorn 工厂模式：

```powershell
uvicorn app.main:build_app --factory --host 127.0.0.1 --port 8000
```

前端（Vue 3 + Vite + Element Plus）开发/重新构建：

```powershell
cd frontend
npm install
npm run dev      # 开发模式 http://127.0.0.1:5173，/api 已代理到 8000
npm run build    # 产物输出 frontend/dist，FastAPI 自动在 / 托管
```

## 前端页面

| 页面 | 功能 |
|---|---|
| 对话 | **左侧会话栏**：聊天自动保存为会话（一个会话一个 `storage/sessions/<id>.json`），可新建 / 切换 / 删除，刷新或重启后仍可找回，点历史会话会回放消息与执行流程（开关开启时保存的）；**时间标记**：每个会话显示相对时间（今天/昨天 HH:mm 或日期时间），鼠标悬停可看创建/更新时间，消息气泡与顶部当前会话也带时间；**文件夹分组**：支持新建/编辑/删除文件夹、折叠展开、把会话移动到文件夹（或移出到未分组）、在文件夹内直接新建会话；文件夹可**关联本地文件夹**（「选择文件夹 ▾」下拉目录选择器：可逐级进入子目录、上一级、切换允许根目录、选择当前文件夹，也可点「清除」取消关联；文件夹下方显示关联路径并可点「打开」在文件管理器中定位；仅归类定位用，不改变智能体文件工具沙箱）；选择 简单智能体 / 复杂智能体（前端显式选择）；SSE 异步流式输出、来源 chips、Markdown 渲染；**每条消息气泡底部自带「复制」按钮**（复制原始 Markdown，非渲染后 HTML；点击后短暂显示「已复制」）；选复杂时右侧有**工作流下拉**（可选不同工作流，记住上次选择，请求带 `workflow_id`；主管编排的工作流标注「主管编排」且提示显示「N 个下属节点」而非连线数）；顶部**「长期记忆」开关**（默认开，记住选择；开启时注入画像与相关记忆并在回答后自动抽取，关闭则不注入也不学习）；顶部**「调用流程」开关**开启后显示执行流程时间线：节点开始/完成（第几次、模型、耗时、字数、完整产出）、节点内工具调用（参数/返回）、主管调度决策（分派给哪个节点/结束调度）、路由判断、回环重写提示（answer_reset）、汇总 |
| 工作流 | **画布式节点编辑器**：固定「开始」入口（不参与模型调用、不可删不可配，可拖动/可缩放；**新增节点不会自动连线**，需「添加连线」后先点「开始」再点节点才从开始连出，多条=并行起点）；方框=节点（**拖动可自由摆放**，右下角「⋯」配置名称/角色/模型/工具/知识库，右下角手柄可拖拽改宽高，位置/尺寸随工作流保存；「复位排版」回到自动布局）；连线自主画箭头：**同一节点多条出边自动画成「一支主干分多支箭头」并行分支**，**多条入边自动合并成一根箭头进节点**，单箭头=串行；点箭头设条件/断开/删除，回环为橙色虚线；自动排版（随拖动/缩放实时重排）；高级设置：最终输出来源/最大迭代次数；载入示例 / 保存即生效；保存校验：每个节点必须能从「开始」到达，开始连出的节点不能同时有上游 |
| 知识库 | 拖拽上传 .md/.txt/.pdf、文档列表、删除、清空、检索测试（带分数） |
| 工具 / 节点 | 查看已注册工具及来源（知识库 / MCP / 自定义）；新增自定义 HTTP 工具、删除 |
| MCP 服务 | **多服务管理**：可同时添加多个 MCP 服务（stdio / SSE / Streamable HTTP），各自独立连接 / 断开（幂等不报错）、编辑、删除，显示每个服务发现的工具与连接错误；不同服务工具重名自动加服务前缀 |
| 记忆 | **长期记忆管理**：用户画像编辑保存；记忆条目列表（类型/重要度/来源/时间/来源会话）、手动添加 / 编辑 / 删除 / 清空；语义搜索（显示相似度）；显示长期记忆启用状态 |
| 配置 | 模型 / 知识库参数的查看与修改，保存写回 `.env` 并热生效（MCP 改为在「MCP 服务」页管理） |

## 复杂智能体：多智能体工作流（支持条件回环）

复杂智能体不再是固定链，而是一张由**用户自己连线**的图（`app/workflows/`）：

- **节点**：每个节点就是一个子智能体——**用户自己取名**、角色设定、**独立的模型配置**（model / base_url / api_key，留空回落全局 `.env`）、**可多选工具**、**是否使用知识库**
- **连线**：用户添加 `source → target` 表示「target 等 source 完成后执行」
  - 一个节点有多条出边 → 下游节点**并行**；多条入边 → 等上游**全部**完成后才执行
  - **开始连线**：`starts` 显式列出从「开始」节点连出的节点（多个=并行起点，如 `["researcher","planner"]`）；旧数据 `starts` 省略/缺失时自动取「没有无条件入边」的节点以兼容；其它节点必须能沿连线从「开始」到达（保存时校验，否则 400）；开始连出的节点不能再有上游无条件入边
  - **条件连线**：`when` + `value`，匹配 source 的产出决定去向。内置 9 种规则：

    | when | 含义 | value 示例 |
    |---|---|---|
    | `always` | 无条件（默认路径） | — |
    | `contains` / `not_contains` | 产出包含 / 不包含（忽略大小写） | `VERDICT: REVISE` |
    | `regex` | 产出匹配正则（忽略大小写） | `VERDICT:\s*REVISE` |
    | `equals` | 整段产出（去空白）等于 | `PASS` |
    | `starts_with` / `ends_with` | 整段产出以…开头 / 结尾 | `VERDICT:` / `REVISE` |
    | `json_equals` | 产出里的 JSON 某字段等于期望值（支持 `data.score=8`、`items.0.status=ok`） | `verdict=PASS` |
    | `json_exists` | 产出里的 JSON 存在某字段路径 | `feedback` / `data.verdict` |

    JSON 规则会优先从 ```json 代码块提取，其次整段，再退化到第一个 `{` 到最后一个 `}` 的子串；解析失败视为不命中。
    求值在 `app/workflows/conditions.py`（纯字符串 / JSON 判断，**不执行上传代码**）。
    → 可做「审核不过 → 退回上游重做」的回环
- **回环安全**：无条件连线**不能成环**；带条件的回环受 `max_iterations`（单节点最多执行次数，默认 3）限制，超限自动停止；`recursion_limit` 随之上调
- **最终回答**：`final_node` 指定取哪个节点的产出；为空时由 `finalize` 汇总终点（无出边节点）产出；流式只透传 `finalize`（中间智能体的 token 不推给前端）；来源从最终状态回填 `citation`
- **节点重跑**：同一节点再次执行时（回环重试），prompt 会带上「你上一轮的产出」+ 前置节点（如审核意见），便于定向修改
- **校验**：节点 id 唯一合法、连线端点存在、不能自连、条件值非空/正则可编译、同源有条件连线时最多一条无条件默认线、**无条件连线无环**、工具必须已注册；失败返回 400 带原因
- **编排方式（两种）**：页面顶部切换「图编排（连线）」/「主管编排（自动调度）」，随工作流保存
  - **图编排**：即上述用箭头连线的 DAG/条件回环模式（默认）
  - **主管编排**：`orchestration="supervisor"`；节点即下属 worker（无需连线），主管智能体用主管模型按任务动态挑选节点并下发子任务，工作完成后由主管汇总（或取 `final_node` 指定节点产出）作为最终回答；`supervisor` 配置含 `role` / `model`（model/base_url/api_key，留空回落全局）/ `max_steps`（最多调度步数，默认 6）；`max_iterations` 仍限制单节点执行次数；前端以简洁卡片列表展示主管与下属节点，无画布连线；模板 `supervisor` 可直接载入
- **多工作流库**：`storage/workflows.json`（`{active_id, items:[{id, workflow}]}`）；**工作流名称唯一**（新建/保存/恢复默认时与其它条目重名会被 400 拦截）；「载入示例」只替换节点/连线/高级设置，**保留当前工作流名称**；首次启动自动从旧 `storage/workflow.json` 迁移（内容匹配模板则覆盖对应模板，否则追加为自定义工作流）并附带 `research`（研究与写作）/ `novel`（小说创作）两套模板；`PUT /api/workflow`、新建/删除/恢复默认、模板保存、工具表变化后 `refresh_agents()` 为每套工作流重建 Agent；对话请求带 `workflow_id` 选择对应工作流
- **前端**：工作流页是画布式节点编辑器——节点方框点「⋯」配置名称/角色/模型/工具/知识库；「添加连线」后点起点、终点画箭头（单箭头串行、多箭头并行，Esc 退出连线模式）；点箭头设置条件或删除（条件箭头橙色虚线）；「高级设置」里配最终输出来源/最大迭代次数；载入示例（研究与写作 / 小说创作）；节点 `api_key` 不回显
- **内置联网工具**：`web_search`（Bing 结果解析，无需 API Key）与 `fetch_webpage`（抓网页正文），可在节点「工具」里多选
- **对话与工具的调用上限护栏**：带工具的节点（`create_agent` 子 Agent）单次运行最多 8 次模型调用（`ModelCallLimitMiddleware(run_limit=8)` + `recursion_limit=18`），简单智能体单轮最多 12 次；达到上限自动结束并保留已有产出，避免工具循环把上下文越滚越大
- **内置文件操作工具**（LangChain `FileManagementToolkit`）：`read_file`、`write_file`、`list_directory`、`copy_file`、`move_file`、`file_delete`、`file_search`；统一沙箱在 `workspace/`（`PA_FILE_ROOT` 可改，越界路径返回 `Access denied`），启动时自动创建目录；简单智能体与工作流节点都可在「工具」里勾选

### 示例：小说创作（审核回退，模板 `novel`）

```
资料搜集员(web_search + fetch_webpage) → 小说编写者 → 审核编辑
                                              ↑             │
                                              └─ VERDICT: REVISE（条件连线，回环）
```

- 审核输出 `VERDICT: PASS` → 条件不命中且无默认连线 → 结束汇总，最终输出取 `final_node = writer`
- 审核输出 `VERDICT: REVISE` → 条件命中 → 退回「小说编写者」；写手拿到「上一轮草稿 + 审核意见」重写，最多 `max_iterations` 次

```json
{
  "name": "小说创作（审核回退）",
  "max_iterations": 3,
  "final_node": "writer",
  "nodes": [
    {"id": "searcher", "name": "资料搜集员", "role": "…", "tools": ["web_search", "fetch_webpage"]},
    {"id": "writer", "name": "小说编写者", "role": "…"},
    {"id": "reviewer", "name": "审核编辑", "role": "第一行必须只写 `VERDICT: PASS` 或 `VERDICT: REVISE`…"}
  ],
  "edges": [
    {"source": "searcher", "target": "writer"},
    {"source": "writer", "target": "reviewer"},
    {"source": "reviewer", "target": "writer", "when": "contains", "value": "VERDICT: REVISE"}
  ]
}
```

默认工作流（4 节点 3 连线，模板 `research`）：

```
        资料检索员   思路拆解师      （两个起点并行）
             \        /
             内容撰写者             （等两位都完成）
                 |
              审校编辑              （串行）
                 |
             finalize → 最终回答
```

- `model` 三项都可空（回落全局配置）；有 `tools` 的节点走 `create_agent` 子 Agent（可多步调用工具），无工具则是单次角色 prompt 调用
- 没有任何连线的多个节点会同时开始并行执行，终点产出汇总为最终回答

## API

| 接口 | 说明 |
|---|---|
| `GET /` | Vue 前端页面（`frontend/dist` 未构建时返回 503，提示先构建） |
| `GET /docs` | FastAPI 自带的 Swagger 调试页 |
| `GET /api/agents` | 可选智能体列表（simple / complex） |
| `GET /api/workflows` · `POST /api/workflows` | 工作流库列表（含 `active_id`）/ 新建工作流（`{name, template?}`，默认单节点可运行） |
| `DELETE /api/workflows/{id}` · `POST /api/workflows/{id}/activate` | 删除工作流（至少保留一个）/ 设为激活 |
| `GET /api/workflow?id=` · `PUT /api/workflow` | 读取 / 保存指定（`?id=` / body 带 `id`，缺省为激活）工作流（校验 + 热生效） |
| `GET /api/workflow/templates` | 工作流示例模板（research / novel） |
| `POST /api/workflow/reset` | 恢复默认模板（body 可带 `id`；`novel` 恢复小说模板、其它恢复研究写作模板） |
| `GET /api/sessions` | 会话历史列表（标题、消息数、时间、预览、`folder_id`，按最近更新倒序）+ 文件夹列表 `folders` |
| `GET /api/sessions/{id}` · `PATCH /api/sessions/{id}` · `DELETE /api/sessions/{id}` | 读取会话消息（含流程事件）/ 重命名（`title`）或移动到文件夹（`folder_id`，空字符串=移出）/ 删除 |
| `GET /api/session-folders` · `POST /api/session-folders` | 文件夹列表（含会话数、`local_path`）/ 新建文件夹（`{name, local_path?}`；`local_path` 可关联本地绝对目录，可为空） |
| `PATCH /api/session-folders/{id}` · `DELETE /api/session-folders/{id}` | 编辑文件夹（`name` / `local_path` 传谁改谁，`local_path=""` 取消关联）/ 删除文件夹（会话回到未分组，不删除会话） |
| `POST /api/session-folders/{id}/open` | 在系统文件管理器中打开文件夹关联的本地目录（未关联返回 400） |
| `GET /api/fs/dirs?path=` | 浏览受控本地目录（仅 `PA_FS_ROOTS` 允许的根目录，越界 403；默认用户主目录 + 项目根；返回当前路径、上级目录、子目录、允许根 `roots`；供文件夹关联本地文件夹时选择） |
| `POST /api/chat/stream` | SSE 流式返回（推荐）；结束后自动保存本轮问答到会话 |
| `POST /api/chat` | 一次性 JSON 返回；同样保存会话 |
| `GET /api/health` | 健康检查 |
| `GET /api/config` · `PUT /api/config` | 读取（脱敏）/ 更新配置（写回 `.env`，热生效） |
| `GET /api/knowledge/stats` | 知识库统计 |
| `GET /api/knowledge/documents` | 文档列表 |
| `POST /api/knowledge/upload` | 上传文档（multipart，字段名 `file`） |
| `POST /api/knowledge/search` | 检索测试（带分数） |
| `DELETE /api/knowledge/documents/{name}` | 删除文档及其向量块 |
| `POST /api/knowledge/reset` | 清空向量库 |
| `GET /api/tools` | 工具列表（含来源 knowledge / mcp / custom） |
| `POST /api/tools` | 注册自定义 HTTP 工具 |
| `DELETE /api/tools/{name}` | 删除自定义工具 |
| `GET /api/mcp/servers` | 列出所有 MCP 服务及状态（`connected / tools / error`） |
| `POST /api/mcp/servers` | 新增 MCP 服务（`name / transport / command / url`）；保存后尝试连接，失败只记录在 `server.error` |
| `PATCH /api/mcp/servers/{id}` · `DELETE /api/mcp/servers/{id}` | 编辑并重连 / 删除（断开并注销工具） |
| `POST /api/mcp/servers/{id}/connect` · `POST /api/mcp/servers/{id}/disconnect` | 连接 / 断开单个服务（断开幂等、关闭异常不导致接口报错） |
| `GET /api/mcp/status` | 兼容旧接口：聚合所有服务状态 |
| `GET /api/memory` · `PUT /api/memory/profile` | 读取记忆（enabled / profile / items）/ 保存用户画像 |
| `POST /api/memory/items` · `DELETE /api/memory/items` | 手动添加记忆条目 / 清空全部条目 |
| `PATCH /api/memory/items/{id}` · `DELETE /api/memory/items/{id}` | 编辑（内容/类型/重要度）/ 删除单条记忆 |
| `POST /api/memory/search` | 语义搜索记忆（返回带相似度分数的条目，供记忆页测试） |

请求体：

```json
{"message": "什么是 RAG？", "session_id": "u1", "stream": true, "agent": "complex", "workflow_id": "novel", "show_process": false, "use_memory": true}
```

- `session_id` 不传会自动生成唯一值（每次新会话，不会串记忆）；要续接请传同一个 `session_id`
- `agent`：`simple` / `complex` 显式选择智能体（前端必选）；不传或 `auto` 时按复杂度启发式判断
- `workflow_id`：复杂智能体使用的工作流 id（`GET /api/workflows` 返回）；不传用激活工作流，不存在返回 404
- `use_memory`（默认 `true`）：是否使用长期记忆（注入用户画像/相关记忆并在回答后自动抽取）；会话最近历史 + 滚动摘要始终启用
- `show_process`（默认 `false`）：是否推送执行流程事件（SSE 里额外出现 `type=process` 帧）
- 非流式响应的 `sources` 是本次回答检索命中的来源 `doc_id` 列表（没命中则为空）

SSE 每帧格式：

```
data: {"type": "token", "content": "…", "metadata": {}}

```

`type` 取值：`token` / `tool_call` / `tool_result` / `citation` / `process` / `usage` / `done` / `error`

`citation` 事件形如 `{"type":"citation","content":"","metadata":{"sources":["doc_a","doc_b"]}}`，
是检索工具返回时推的来源；`done` 是结束标记。

`usage` 帧（回答结束前推一次）形如 `{"type":"usage","content":"","metadata":{"input_tokens":1000,"output_tokens":200,"cache_hit_tokens":600,"cache_miss_tokens":400,"total_tokens":1200,"calls":2}}`，
是本次请求内所有模型调用（工作流各节点、节点内工具子 Agent、简单智能体）的 token 用量合计（含 DeepSeek 缓存命中字段）；
非流式 `/api/chat` 返回体也带 `usage`；会话历史里每条助手消息同样保存 `usage`。

`show_process=true` 时还会推 `process` 帧（`metadata.kind` 区分）：

| kind | metadata | 含义 |
|---|---|---|
| `agent` | `name` | 本次使用的 Agent（`simple_agent` / `workflow_agent`） |
| `node_start` | `node, name, visit, model, tools, use_knowledge` | 工作流某节点开始执行（`visit` 第几次、所用模型、工具） |
| `node_end` | `node, name, visit, model, chars, elapsed_ms, preview, output` | 节点完成（耗时毫秒、字数、`preview` 为 160 字兜底，**`output` 是完整产出**，前端流程面板完整展示、保留换行） |
| `tool_call` | `node, name, tool, args` | 节点内子 Agent 调工具（工具名 + 参数 JSON，来自异步 callback） |
| `tool_result` / `tool_error` | `node, name, tool, preview/error`（`tool_result` 另带 `output` ≤4000 字） | 工具返回 / 失败预览 |
| `route` | `node, name, to, to_name, reason` | 条件路由决策（`条件命中：contains(…)` / `默认连线（无条件）` / `达到最大执行次数 N，跳过回环` / `未命中任何条件`） |
| `answer_reset` | `node, name, round` | 回环重跑「最终输出节点」：前端清空已流出的旧稿，准备接收新稿 |
| `finalize` | `chars, preview` | 汇总最终回答 |

流程事件由工作流节点/路由函数经 LangGraph `stream_mode=["messages","custom"]` 写出（回调里拿不到 writer，所以在节点内先 `get_stream_writer()` 捕获再传给 callback）。关闭 `show_process` 时只推 `messages`，不会出现 `process` 帧。

### 流式输出机制（异步）

- **HTTP**：`ChatController.chat_stream` 是 async 生成器 + `StreamingResponse`（SSE）。
- **Agent**：`BaseAgent.astream` 用 `await graph.astream(..., stream_mode="messages")`（开流程时加 `"custom"`）。
- **工作流节点**：全部是 `async` 函数——`await model.ainvoke(...)`、`await sub_agent.ainvoke(...)`、知识检索 `await asyncio.to_thread(knowledge.search, ...)`；并行节点在 asyncio 事件循环里并发。
- **最终回答真实流式**：只有「最终输出节点」（`final_node`，否则单汇点）的 token 被 `stream_nodes` 放行，模型边生成边推；回环重跑时推 `answer_reset` 让前端清空旧稿。中间节点的 token 被过滤。
- **兜底分片**：最终节点带工具（内部 `create_agent` 的 token 不带本节点名）或需要合并多汇点等取不到可透传 token 的情况，`BaseAgent.astream` 结束后从最终状态取答案，按 24 字/片 + 10ms 间隔分片推 token。
- **简单智能体**：`create_agent` 的 LLM token 本身就是逐 token 流出；工具参数分片（无 name 的 `tool_call_chunks`）转成 `process` 帧 `kind=tool_args`，前端拼到工具调用步骤上。

前端消费（fetch + ReadableStream，记住要缓冲半帧）：

```javascript
const resp = await fetch('/api/chat/stream', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ message, session_id })
});
const reader = resp.body.getReader();
const decoder = new TextDecoder();
let buffer = '';
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  const frames = buffer.split('\n\n');
  buffer = frames.pop();
  for (const frame of frames) {
    if (frame.startsWith('data:')) {
      const chunk = JSON.parse(frame.slice(5));
      console.log(chunk.type, chunk.content);
    }
  }
}
```

## 安全与访问控制

- **写操作校验**：所有 `/api/*` 的 POST/PUT/PATCH/DELETE 必须带请求头 `X-PA-Client: 1`；若浏览器附带 `Origin` / `Sec-Fetch-Site`，必须同源，否则返回 403。前端 `api.js` 与流式对话请求已自动携带该头（外部 curl 调用写接口也需带此头）。
- **密钥不落业务数据**：工作流节点/主管的 `api_key` 保存前通过 `app/security.py` 转成 `@env:NAME` 引用——能匹配已有环境变量则复用（如 `RAG_LLM_API_KEY`），否则生成 `PA_WF_KEY_<hash>` 写入项目 `.env`（尽力设 0600 权限）并只保存引用；`storage/workflows.json` 不出现明文密钥；构造模型时再解析引用。流式错误信息经 `redact()` 脱敏后返回；`.env` 已被 `.gitignore` 忽略。
- **明文密钥扫描**：`python scripts/scan_secrets.py [目录]` 扫描工作区源码中的 `sk-...` 疑似密钥（跳过 `.env`、依赖、构建产物与 storage），发现返回退出码 1。
- **本地目录浏览受控**：`GET /api/fs/dirs` 仅允许访问 `PA_FS_ROOTS` 配置的根目录（`os.pathsep` 分隔的绝对路径；未配置时默认 `用户主目录 + 项目根`）；越界返回 403，符号链接越界条目自动过滤。
- **会话文件夹关联本地目录的语义**：用于会话归类与「打开」按钮定位，**不会改变**智能体文件工具沙箱（始终为 `PA_FILE_ROOT`，默认 `workspace/`）。
- 服务默认仅监听 `127.0.0.1`（`PA_HOST`）；改为对外监听前请自行加反向代理鉴权。

## 日志 / 异常 / 取消与成本护栏

- **日志**：`app/logging_config.py` 在 `create_app` 时初始化（控制台 + `storage/logs/app.log` 轮转，2MB×3），所有日志经 `redact()` 脱敏，`PA_LOG_LEVEL` 控制级别；流式失败、节点失败、工作流构建失败、会话保存/记忆调度失败都有带上下文的异常日志。
- **异常**：`BaseAgent.astream` 捕获异常 → 记录日志 + 推送本次 `usage` 帧 + 脱敏后的 `error` 帧；`POST /api/chat` 将超时/网络/预算等异常转成 502/429 与可读中文；工作流节点异常包装为「节点「名称」执行失败：…」。
- **取消与心跳**：
  - 前端「停止生成」→ `AbortController.abort()` 中断 fetch；
  - 后端检测客户端断开（`request.is_disconnected()`）或被取消即停止并 `aclose` 生成器，**保存已生成的部分内容**（`error="生成已取消"`）；
  - 节点长时间无输出时每 15 秒推送 SSE 注释帧 `: ping`（`SSE_HEARTBEAT_SECONDS`），且不会取消正在执行的生成任务，防止代理/浏览器空闲断流。
- **成本护栏**（`BaseAgent` 每次请求的 `UsageTracker`，`raise_error=True` 使超限异常中断执行）：
  - `PA_MAX_TOKENS_PER_REQUEST`（默认 120000，0 关闭）：单次请求所有模型调用（工作流节点/工具子 Agent/主管）累计 input+output 超限即抛 `TokenBudgetExceeded` 终止；
  - `PA_MAX_MODEL_CALLS_PER_REQUEST`（默认 40，0 关闭）：单次请求模型调用次数上限；
  - 流式返回脱敏 `error` 帧并保留已生成内容与已统计 usage；非流式返回 429。

## 持久化（SQLite）

- 会话与文件夹存 `storage/sessions/sessions.db`（SQLite WAL）：`sessions`、`folders`、`session_folder`、`meta` 表；写操作 `BEGIN IMMEDIATE` + `busy_timeout=5000`，多标签页并发写入不会互相覆盖。
- 首次启动自动一次性迁移旧版 `storage/sessions/*.json` 与 `_folders.json`（原文件保留不删除，避免误删数据）。
- 工作流库 / 长期记忆 / MCP 配置 / 自定义工具仍使用 JSON 文件（低并发、原子替换写入）；`storage/` 已被 `.gitignore` 忽略。

## 检索重排（RAG 质量）

- `app/knowledge/rerank.py`：向量相似度 + 关键词覆盖（中文二元字组、英文单词）+ 短语命中融合；`PA_RERANK_WEIGHT` 默认 `0.25`（设 0 关闭），开启时先向量多召回 `top_k*3`（上限 20）再重排取前 `top_k`。
- `PA_RETRIEVE_MIN_SCORE`（默认 0 不过滤）：过滤融合分低于阈值的命中。
- 知识库检索接口命中新增 `chunk_id / file_name / chunk_index` 字段（保留 `doc_id / content / score`）。
- 前端：对话页新增「停止生成」按钮；非对话页面改用 `defineAsyncComponent` 按需加载；Element Plus / Vue / markdown 独立分包；窄屏下左侧菜单收为图标栏、会话侧栏变顶部横条。

## 自动化测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- `tests/test_smoke.py`（79 项）：核心层单元/冒烟——路由、知识库、工具、工作流定义/编译/主管解析、会话与文件夹、安全与访问控制等。
- `tests/test_api.py`（11 项）：API 层与 SSE 自动化测试（FastAPI TestClient + 假 Agent，不调用真实模型）——SSE 帧与落库、错误脱敏、心跳 `: ping`、断开取消保存部分结果、非流式、预算护栏、旧 JSON→SQLite 迁移、会话文件夹路由与写保护、工作流 API 脱敏/主管计数、检索重排。

## 扩展点（开闭原则）

| 想加什么 | 怎么做 | 要改的现有代码 |
|---|---|---|
| 新的 Agent 类型 | 继承 `BaseAgent`，实现 `_compiled_graph()`；在 `main.build_router` 里 `router.register(...)` | 无 |
| 新的 MCP 传输方式 | 继承 `MCPTransport`；在 `build_transport()` 加一个分支 | 加分支 |
| 新的向量库 | 实现 `VectorStore` 接口；改 `build_knowledge_base` 一处 | 改工厂 |
| 新的 Embedding 模型 | 实现 `BaseEmbedding`；改工厂一处 | 改工厂 |
| 新的切分器 | 继承 `BaseSplitter`；改工厂一处 | 改工厂 |
| 新工具 | `ToolRegistry.register(...)`；`as_graph_nodes()` 自动可用 | 无 |
| 新中间件 | 继承 `AgentMiddleware` 实现钩子 | 无 |
| 新节点类型 | 继承 `WorkflowNode`，实现 `execute(state)` | 无 |

## 对话记忆系统

三层记忆：

| 层 | 实现 | 说明 |
|---|---|---|
| 工作记忆 | `BaseAgent._build_input` + Controller `_prepare_request` | 每次请求显式携带最近 N 轮原文（默认 `PA_MEMORY_HISTORY_TURNS=4` 轮）+ 记忆上下文块；**不再依赖进程内检查点**（请求级临时 thread_id，结束后清理），重启后仍可恢复上下文；修复工作流多轮（`_question` 取最后一条 human 消息、每请求独立状态） |
| 会话摘要 | `MemoryService.summarize_session` + `SessionStore.update_summary` | 超出保留轮数的较早消息在回答结束后后台合并为滚动摘要（≤300 字），写入会话文件的 `summary: {text, covered, updated_at}`（原始消息仍保留） |
| 长期记忆 | `MemoryStore`（`storage/memory.json`）+ `MemoryService` | `profile` 用户画像（始终注入）+ `items` 记忆条目（类型/重要度/来源/来源会话）；回答后按当前问题做 BGE 向量相似度检索 Top-K（阈值 `PA_MEMORY_MIN_SCORE`，默认 0.35）并注入上下文；记忆页可手动增删改查；回答结束后后台自动抽取 0~3 条（JSON 抽取 → 重要度/敏感信息过滤 → 文本+语义去重），可用对话页「长期记忆」开关或 `use_memory=false` 关闭 |

配置（`.env`）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PA_MEMORY_ENABLED` | `1` | 长期记忆总开关（0 关闭注入/抽取/检索；摘要与历史仍工作） |
| `PA_MEMORY_TOP_K` | `4` | 每次检索注入的长期记忆条数上限 |
| `PA_MEMORY_MIN_SCORE` | `0.35` | 语义相似度阈值（余弦） |
| `PA_MEMORY_HISTORY_TURNS` | `4` | 最近保留原文的轮数（每轮=2 条消息，超出进入滚动摘要） |
| `PA_MEMORY_SUMMARY_CHARS` | `600` | 滚动摘要最大长度（字符） |
| `PA_MEMORY_AUTO_EXTRACT` | `1` | 回答后自动抽取长期记忆（0 关闭自动抽取，不影响手动管理） |

存储：`storage/memory.json`（画像+条目）、`storage/memory_vectors.json`（条目向量缓存，自动生成）、`storage/sessions/<id>.json` 新增 `summary` 字段。同一会话的后台摘要/抽取串行执行，避免写入交错。

## MCP 接入

MCP 服务配置保存在 `storage/mcp_servers.json`（`{"items":[{id,name,transport,command,url,enabled}]}`）；首次启动会把旧 `.env` 里的 `PA_MCP_*` 单组配置自动迁移为 `legacy` 服务。

- 页面「MCP 服务」可添加任意多个服务（`streamable_http` / `sse` / `stdio`），各自独立连接、断开、编辑、删除；保存时自动尝试连接
- 服务启动时自动连接所有 `enabled=true` 的服务；单个服务失败只在卡片上显示 error，不影响其它服务
- 每个服务的连接由专属后台任务持有（connect 与 close 在同一任务），断开是幂等的：未连接或底层 SDK 关闭报错都不会让接口 500
- 不同服务出现同名工具时，后来注册的会自动加 `{服务id}__` 前缀（如 `mcp_ab12cd__search`），避免覆盖已有工具
- 实现：`app/tools/mcp_servers.py`（配置存储/校验）、`app/tools/mcp_manager.py`（多连接管理）、`app/tools/mcp_runtime.py`（单连接封装）、`app/tools/transport.py`（stdio / SSE / Streamable HTTP）
- 命令行 `ask` 不加载 MCP（不维持长驻会话）

# =============================================================================
# 功能说明：使用InMemorySaver实现会话状态保存
# 使用场景：
# >   - 开发测试环境
# >   - 单进程应用
# >   - 不需要持久化的场景
# # 版本说明：LangGraph组件
# # 注意事项：
# >   1. 内存检查点进程重启后丢失
# >   2. 适合临时测试或开发
# >   3. 生产环境建议使用MySQL等持久化存储
# =============================================================================

from langchain.agents import create_agent
from langchain_core.stores import InMemoryStore
from langgraph.checkpoint.memory import InMemorySaver
from init_llm import llm

# =============================================================================
# 创建检查点和存储
# InMemorySaver: 对话状态持久化（短期记忆）
# InMemoryStore: 跨会话数据存储（长期记忆）
# =============================================================================

checkpointer = InMemorySaver()

agent = create_agent(
    model = llm,
    tools = [],
    checkpointer=checkpointer,                  # 传入检查点器
    store = InMemoryStore()                       # 传入存储（可选）
)

# =============================================================================
# Session 1
# 说明：不同的thread_id代表不同的会话
# =============================================================================

config1 = {"configurable": {"thread_id": "session_001"}}

resp1 = agent.invoke(
    {"messages": [{"role": "user", "content": "你好，我叫张三"}]},
    config=config1
)
print(resp1["messages"][-1].content)

# =============================================================================
# Session 2
# 说明：不同会话无法访问之前的状态
# 这是因为使用了不同的thread_id
# =============================================================================

config2 = {"configurable": {"thread_id": "session_001"}}

resp2 = agent.invoke(
    {"messages": [{"role": "user", "content": "我叫什么名字？"}]},
    config=config2
)
print(resp2["messages"][-1].content)  # Agent不知道名字（新会话）

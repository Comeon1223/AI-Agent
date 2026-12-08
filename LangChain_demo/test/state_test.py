# =============================================================================
# 功能说明：使用自定义State扩展Agent状态
# 使用场景：
# > - 需要传递用户信息
# > - 需要维护会话上下文
# > - 实现复杂的多轮对话逻辑
# # 版本说明：LangChain 1.0+
# # 注意事项：
# > 1.
# 自定义State需要继承AgentState
# > 2.
# 状态会在每次invoke时更新
# > 3.
# 状态可以用于工具调用的条件判断
# =============================================================================

from langchain.agents import create_agent, AgentState
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from init_llm import deepseek_llm


# =============================================================================
# 自定义状态定义
# 说明：继承AgentState添加自定义字段
# =============================================================================

class CustomState(AgentState):
    """
    自定义会话状态。

    该类扩展了基础AgentState，添加了用户相关的状态字段。

    Attributes:
        user_id: 用户唯一标识符
        hobby: 用户爱好
        other_info: 其他用户信息（字典格式）
    """
    user_id: str  # 用户ID
    hobby: str  # 用户爱好
    other_info: dict  # 其他信息


# =============================================================================
# 创建Agent时指定state_schema
# =============================================================================

agent = create_agent(
    model=deepseek_llm,
    tools=[],
    checkpointer=InMemorySaver(),
    state_schema=CustomState  # 指定自定义状态
)

config = {"configurable": {"thread_id": "session001"}}

# =============================================================================
# 调用时传入自定义状态
# 说明：状态会保存到Checkpoint中
# =============================================================================

resp1 = agent.invoke({
    "messages": [{"role": "user", "content": "你好，我叫张三"}],
    "user_id": "user001",  # 自定义状态
    "hobby": "旅游、滑雪、喝茶",  # 自定义状态
    "other_info": {"age": 28, "gender": "男"}  # 自定义状态
}, config=config)
print(resp1["messages"][-1].content)

# =============================================================================
# 查询当前状态
# 说明：get_state返回当前会话的所有状态
# =============================================================================

state = agent.get_state(config=config)
print(state)

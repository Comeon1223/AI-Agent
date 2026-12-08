# =============================================================================
# 功能说明：在工具中通过Command对象修改状态
# 使用场景：
# > - 工具执行后需要更新上下文
# > - 需要在工具中添加消息
# > - 实现条件性的状态更新
# # 版本说明：LangGraph Types
# # 注意事项：
# > 1.
# Command是状态更新的原子操作
# > 2.
# 可以同时更新多个字段
# > 3.
# 必须提供正确的tool_call_id
# =============================================================================

from langchain.agents import create_agent, AgentState
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from init_llm import deepseek_llm


# =============================================================================
# 工具1：获取信息
# 说明：读取ToolRuntime中的状态
# =============================================================================

@tool
def get_info(runtime: ToolRuntime) -> str:
    """
    获取用户信息。

    Args:
        runtime: 运行时对象，包含状态和工具调用信息

    Returns:
        用户信息字符串
    """
    # =================================================================
    # 通过runtime.state访问状态
    # 说明：runtime是LangGraph自动注入的上下文对象
    # =================================================================
    user_id = runtime.state["user_id"]
    user_level = runtime.state["user_level"]
    return f"用户ID: {user_id}, 用户等级: {user_level}"


# =============================================================================
# 工具2：更新信息
# 说明：使用Command对象更新状态
# =============================================================================

@tool
def update_info(runtime: ToolRuntime, user_id: str, user_level: str) -> Command:
    """
    更新用户信息。

    Args:
        runtime: 运行时对象
        user_id: 新用户ID
        user_level: 新用户等级

    Returns:
        Command对象，用于更新状态和添加消息
    """
    # =================================================================
    # 参数验证
    # 说明：如果参数无效，返回错误消息而不更新状态
    # =================================================================
    if not user_id or not user_level:
        return Command(update={
            "messages": [ToolMessage(
                content=f"用户ID不能为空或用户等级不能为空",
                tool_call_id=runtime.tool_call_id
            )]
        })

    # =================================================================
    # 使用Command更新状态
    # Command参数说明：
    #   - update: 要更新的状态字段
    #   - messages: 要添加的消息（ToolMessage）
    # 返回后，Agent会使用更新后的状态继续执行
    # =================================================================
    return Command(update={
        "user_id": user_id,  # 更新user_id
        "user_level": user_level,  # 更新user_level
        "messages": [ToolMessage(
            content=f"用户信息已经更改，用户ID: {user_id}, 用户等级: {user_level}",
            tool_call_id=runtime.tool_call_id
        )]
    })


# =============================================================================
# 自定义状态定义
# =============================================================================

class CustomState(AgentState):
    user_id: str
    user_level: str


# =============================================================================
# 创建Agent
# =============================================================================

agent = create_agent(
    model=deepseek_llm,
    tools=[get_info, update_info],
    checkpointer=InMemorySaver(),
    state_schema=CustomState
)

config = {"configurable": {"thread_id": "session001"}}

# =============================================================================
# 测试：获取信息
# =============================================================================

resp1 = agent.invoke({
    "messages": [{"role": "user", "content": "获取我的信息"}],
    "user_id": "user_001",
    "user_level": "VIP",
}, config=config)
print(resp1["messages"][-1].content)

# =============================================================================
# 测试：更新状态
# =============================================================================

resp2 = agent.invoke({
    "messages": [{"role": "user", "content": "我把我的信息user_id改成 user_002，用户等级改成 normal"}]},
    config=config
)
print(resp2["messages"][-1].content)

# =============================================================================
# 验证状态已更新
# =============================================================================

state = agent.get_state(config=config)
print(state)

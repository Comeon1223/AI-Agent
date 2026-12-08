# =============================================================================
# 功能说明：使用before_model和after_model中间件实现状态统计
# 使用场景：
# > - 统计工具调用次数
# > - 统计模型调用次数
# > - 实现限流逻辑
# # 版本说明：LangChain 1.0+ 中间件API
# # 注意事项：
# > 1.
# 中间件函数必须返回dict（要更新的状态）
# > 2.
# before_model在模型调用前执行
# > 3.
# after_model在模型调用后执行
# =============================================================================

from langchain.agents import create_agent, AgentState
from langchain.agents.middleware import before_model, after_model
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import ToolRuntime
from langgraph.runtime import Runtime
from init_llm import deepseek_llm


@tool
def get_weather(city: str) -> str:
    """根据城市名称获取天气信息"""
    return f"{city}天气晴朗"


# =============================================================================
# 模型调用前中间件
# 说明：统计已执行的工具调用次数
# =============================================================================

@before_model
def before_model(state: AgentState, runtime: Runtime) -> dict:
    """
    模型调用前中间件。

    该中间件在每次模型调用前执行，统计工具调用次数。

    Args:
        state: 当前Agent状态，包含所有messages
        runtime: 运行时对象

    Returns:
        dict: 要更新的状态字段
    """
    print("before_model state:", state)

    # =================================================================
    # 统计工具调用次数
    # 说明：遍历messages，统计ToolMessage数量
    # =================================================================
    tool_call_count = len([msg for msg in state["messages"] if isinstance(msg, ToolMessage)])
    return {"tool_call_count": tool_call_count}


# =============================================================================
# 模型调用后中间件
# 说明：统计模型调用次数
# =============================================================================

@after_model
def after_model(state: AgentState, runtime: Runtime) -> dict:
    """
    模型调用后中间件。

    该中间件在每次模型调用后执行，统计模型调用次数。

    Args:
        state: 当前Agent状态
        runtime: 运行时对象

    Returns:
        dict: 要更新的状态字段
    """
    print("after_model state:", state)

    # 获取当前调用次数（初始为0）
    model_call_count = state.get("model_call_count", 0)
    # 增加计数
    model_call_count += 1
    return {"model_call_count": model_call_count}


# =============================================================================
# 自定义状态
# =============================================================================

class CustomState(AgentState):
    tool_call_count: int  # 工具调用计数
    model_call_count: int  # 模型调用计数


# =============================================================================
# 创建Agent
# =============================================================================

agent = create_agent(
    model=deepseek_llm,
    tools=[get_weather],
    middleware=[before_model, after_model],  # 注册中间件
    checkpointer=InMemorySaver(),
    state_schema=CustomState
)

config = {"configurable": {"thread_id": "session001"}}

# =============================================================================
# 第一轮对话
# =============================================================================

resp1 = agent.invoke({"messages": [{"role": "user", "content": "你好，我叫张三"}]}, config=config)
print(resp1["messages"][-1].content)

# =============================================================================
# 第二轮对话（会调用工具）
# =============================================================================

resp2 = agent.invoke({"messages": [{"role": "user", "content": "北京天气如何？"}]}, config=config)
print(resp2["messages"][-1].content)

# =============================================================================
# 查看状态统计
# =============================================================================

state = agent.get_state(config=config)
print(state)

# =============================================================================
# 功能说明：在工具中修改长期记忆
# 使用场景：
# > - 保存用户偏好
# > - 更新用户画像
# > - 记录用户交互历史
# # 版本说明：LangGraph Store API
# # 注意事项：
# > 1.
# 使用runtime.store访问Store
# > 2.
# 数据会自动持久化（内存或MySQL）
# > 3.
# 可以在不同会话间共享
# =============================================================================

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langchain.tools import tool, ToolRuntime
from pydantic import BaseModel, Field
from typing import Literal
from init_llm import deepseek_llm
import uuid


# =============================================================================
# Context定义
# =============================================================================

class UserContext(BaseModel):
    user_id: str


# =============================================================================
# Preference参数Schema
# =============================================================================

class UserPreference(BaseModel):
    category: Literal["color", "food", "music"] = Field(
        description="用户偏好类别"
    )
    preference: str = Field(description="具体偏好内容")


# =============================================================================
# 初始化存储
# =============================================================================

store = InMemoryStore()
checkpointer = InMemorySaver()


# =============================================================================
# 工具1：保存用户偏好
# =============================================================================

@tool(args_schema=UserPreference)
def save_user_preference(category: str, preference: str, runtime: ToolRuntime) -> str:
    """
    将用户偏好保存到长期记忆中。

    Args:
        category: 偏好类别（color/food/music）
        preference: 具体偏好内容
        runtime: 运行时对象

    Returns:
        保存成功的确认消息
    """
    user_id = runtime.context.user_id

    # =================================================================
    # 创建命名空间
    # 说明：使用(user_id, "preferences")格式
    # 便于按用户隔离数据
    # =================================================================
    namespace = (user_id, "preferences")

    # =================================================================
    # 生成唯一ID
    # 说明：使用UUID确保每次保存都是新记录
    # 如需覆盖，可使用固定的Key
    # =================================================================
    memory_id = str(uuid.uuid4())

    # =================================================================
    # 保存到Store
    # 说明：runtime.store是Agent的Store实例
    # =================================================================
    runtime.store.put(namespace, memory_id, {
        "category": category,
        "preference": preference,
    })

    return f"已成功保存你的{category}偏好：{preference}"


# =============================================================================
# 工具2：获取用户偏好
# =============================================================================

@tool
def get_user_preferences(runtime: ToolRuntime[UserContext,UserPreference]) -> str:
    """
    从长期记忆中获取用户所有偏好。

    Args:
        runtime: 运行时对象

    Returns:
        用户偏好列表
    """
    user_id = runtime.context.user_id
    namespace = (user_id, "preferences")

    # =================================================================
    # 搜索命名空间下的所有数据
    # =================================================================
    memories = runtime.store.search(namespace)

    if not memories:
        return f"您还没有保存过偏好"

    preferences_list = []
    for mem in memories:
        pref = mem.value
        preferences_list.append(f"- 种类：{pref['category']}，偏好：{pref['preference']}")

    return f"你的偏好有：\n" + "\n".join(preferences_list)


# =============================================================================
# 创建Agent
# =============================================================================

memory_agent = create_agent(
    model=deepseek_llm,
    tools=[save_user_preference, get_user_preferences],
    checkpointer=checkpointer,
    store=store,
    context_schema=UserContext
)

# =============================================================================
# 第一轮：保存颜色偏好
# =============================================================================

result1 = memory_agent.invoke(
    {"messages": [{"role": "user", "content": "请记住我喜欢的颜色是蓝色"}]},
    config={"configurable": {"thread_id": "thread1"}},
    context=UserContext(user_id="current_user")
)
print(f"Agent回复: {result1['messages'][-1].content}")

# =============================================================================
# 第二轮：保存食物偏好
# =============================================================================

result2 = memory_agent.invoke(
    {"messages": [{"role": "user", "content": "我还喜欢的食物是意大利面"}]},
    config={"configurable": {"thread_id": "thread1"}},
    context=UserContext(user_id="current_user")
)
print(f"Agent回复: {result2['messages'][-1].content}")

# =============================================================================
# 第三轮：在新会话中查询所有偏好
# 说明：跨会话访问长期记忆
# =============================================================================

result3 = memory_agent.invoke(
    {"messages": [{"role": "user", "content": "告诉我我都喜欢什么颜色和食物"}]},
    config={"configurable": {"thread_id": "thread2"}},  # 新会话
    context=UserContext(user_id="current_user")
)
print(f"Agent回复: {result3['messages'][-1].content}")

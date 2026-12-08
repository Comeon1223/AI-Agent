# 基础：
# =============================================================================
# 功能说明：使用InMemoryStore实现基础的长期记忆
# 使用场景：
# >   - 存储用户偏好
# >   - 跨会话数据共享
# >   - 实现RAG风格的记忆检索
# # 版本说明：LangGraph Store API
# # 注意事项：
# >   1. Store是持久化的，可以在不同会话间共享
# >   2. 数据按Namespace组织
# >   3. 支持按Key查询和按Namespace搜索
# =============================================================================

# from langchain.agents import create_agent
# from langchain_community.callbacks.llmonitor_callback import UserContextManager
# from langgraph.checkpoint.memory import InMemorySaver
# from langgraph.store.memory import InMemoryStore

# =============================================================================
# 创建内存存储
# 说明：InMemoryStore是Store的内存实现
# =============================================================================

# store = InMemoryStore()
#
# # =============================================================================
# # 定义命名空间
# # 说明：Namespace用于数据分类，类似文件目录
# # 可以是多层嵌套的元组
# # =============================================================================
#
# namespace = ("user1", "preferences")
# a = ("user2", "preferences")
#
# # =============================================================================
# # 写入数据
# # 方法：store.put(namespace, key, value)
# # 说明：
# # >   - namespace: 数据所属的命名空间（必须是元组）
# # >   - key: 数据的唯一标识符
# # >   - value: 要存储的数据（必须是可序列化的）
# # =============================================================================
#
# store.put(
#     namespace,                                  # 命名空间
#     "city",                                     # Key
#     {"like": ["北京", "上海"], "dislike": ["广州"]}  # Value
# )
#
# store.put(
#     a,
#     "fruit",
#     {"like": ["苹果", "香蕉"], "dislike": ["橙子"]}
# )

# =============================================================================
# 读取数据
# 方法：store.get(namespace, key)
# 返回：包含key、value等属性的对象
# =============================================================================

# memory = store.get(namespace, "city")
# print("memory:", memory)
# print("key:", memory.key)
# print("value:", memory.value)

# =============================================================================
# 搜索数据
# 方法：store.search(namespace)
# 说明：返回命名空间下所有数据
# =============================================================================

# all_memory = store.search(a)
# for item in all_memory:
#     print("key:", item.key)
#     print("value:", item.value)

# =============================================================================
# 功能说明：在Agent中集成长期记忆
# 使用场景：
# > - 需要跨会话记住用户信息的场景
# > - 实现个性化推荐
# > - 构建用户画像
# # 版本说明：LangGraph Store API
# # 注意事项：
# > 1.
# 需要同时配置checkpointer和store
# > 2.
# 工具可以通过runtime参数访问store
# > 3.
# context_schema用于传递用户标识
# =============================================================================

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
# from langgraph.prebuilt import ToolRuntime
from langgraph.store.memory import InMemoryStore
# from pydantic import BaseModel
from init_llm import deepseek_llm
from pydantic import BaseModel
from langgraph.prebuilt import ToolRuntime
# =============================================================================
# 初始化存储
# =============================================================================

checkpointer = InMemorySaver()
store = InMemoryStore()

# =============================================================================
# 预存用户信息
# 说明：在Agent运行前预先存储数据
# =============================================================================

store.put(
    ("users",),  # 命名空间
    "user_123",  # Key = 用户ID
    {"name": "张三", "age": 28, "city": "北京", "hobby": "编程、阅读"}
)
store.put(
    ("users",),
    "user_456",
    {"name": "李四", "age": 32, "city": "上海", "hobby": "旅游、摄影"}
)

class UserContext(BaseModel):
    user_id: str  # 用户ID，用于查询长期记忆
# =============================================================================
# 工具：查询用户信息
# 说明：工具内部从Store中读取数据
# =============================================================================

@tool
def get_user_info(runtime: ToolRuntime[UserContext]) -> str:
    """
    从长期记忆中查询用户信息。

    Args:
        runtime: 运行时对象，包含context

    Returns:
        用户信息字符串
    """
    print("runtime:", runtime)

    # =================================================================
    # 从context中获取用户ID
    # 说明：context在调用invoke时传入
    # =================================================================
    user_id = runtime.context.user_id

    # =================================================================
    # 从Store中查询数据
    # 说明：使用与预存相同的命名空间和Key
    # =================================================================
    user_info_item = store.get(("users",), user_id)

    if user_info_item:
        value = user_info_item.value
        return f"用户id:{user_id},用户姓名：{value['name']},用户age:{value['age']}"
    else:
        return "用户不存在"


# =============================================================================
# Context Schema
# 说明：定义传递给Agent的上下文参数
# =============================================================================




# =============================================================================
# 创建Agent
# =============================================================================

agent = create_agent(
    model=deepseek_llm,
    tools=[get_user_info],
    checkpointer=checkpointer,
    store=store,  # 传入Store
    system_prompt="每次查询用户信息时，都要调用工具get_user_info",
    context_schema=UserContext  # 传入Context Schema
)

config = {"configurable": {"thread_id": "session001"}}

# =============================================================================
# 测试：查询用户123
# =============================================================================

resp1 = agent.invoke(
    {"messages": [{"role": "user", "content": "你知道我的信息吗？"}]},
    config=config,
    context=UserContext(user_id="user_123")  # 传入用户ID
)
print(resp1["messages"][-1].content)

# =============================================================================
# 测试：查询用户456
# =============================================================================

resp2 = agent.invoke(
    {"messages": [{"role": "user", "content": "你知道我的信息吗？"}]},
    config=config,
    context=UserContext(user_id="user_456")
)
print(resp2["messages"][-1].content)



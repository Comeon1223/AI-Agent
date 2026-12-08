# =============================================================================
# 功能说明：使用stream方法流式调用Agent
# 使用场景：
# > - WebSocket实时推送
# > - 前端SSE(Server - Sent
# Events)
# > - 需要展示进度的场景
# # 版本说明：LangChain 0.x+
# # 注意事项：
# > 1.
# stream返回生成器
# > 2.
# 每个chunk是执行过程中的一个步骤
# > 3.
# 可以配合stream_mode控制输出内容
# =============================================================================

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from init_llm import llm


@tool
def query_customer_data(customer_id: str) -> dict:
    """
    查询客户基本信息。

    Args:
        # customer_id: 客户ID

    Returns:
        客户信息字典
    """
    return {
        "customer_id": customer_id,
        "name": "张三",
        "level": "VIP",
        "join_date": "2023-01-15"
    }


# =============================================================================
# 创建Agent（带检查点支持）
# 说明：InMemorySaver用于会话状态持久化
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[query_customer_data],
    checkpointer=InMemorySaver()
)

# =============================================================================
# 配置参数
# 说明：configurable.thread_id用于区分不同会话
# =============================================================================

config = {"configurable": {"thread_id": "xxx"}}

# =============================================================================
# 流式调用Agent
# 参数说明：
# > - stream_mode: 输出模式
# > - "checkpoints": 输出检查点状态
# > - "updates": 输出每步更新
# > - "messages": 输出消息增量
# > - "custom": 自定义输出
# =============================================================================

for chunk in agent.stream(
        {"messages": [{"role": "user", "content": "查询客户ID为12345的完整信息"}]},
        config=config,
        stream_mode="checkpoints"
):
    print(chunk)
    print("-" * 50)

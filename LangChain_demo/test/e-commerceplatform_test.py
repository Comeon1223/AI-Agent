# =============================================================================
# 功能说明：完整的电商客服示例，结合短期记忆、长期记忆、上下文和消息摘要
# 使用场景：
# > - 企业级客服系统
# > - 需要个性化服务的电商平台
# > - 复杂的多轮对话场景
# # 版本说明：LangChain 1.0+
# # 注意事项：
# > 1.
# 需要MySQL数据库支持
# > 2.
# SummarizationMiddleware用于长对话摘要
# > 3.
# 建议结合生产环境进行优化
# =============================================================================

import uuid
import warnings
from typing import Optional
from pydantic import BaseModel, Field
from langchain.agents import create_agent, AgentState
from langchain.agents.middleware import SummarizationMiddleware, wrap_tool_call
from langchain_core.tools import tool
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver
from langgraph.store.mysql.pymysql import PyMySQLStore
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from init_llm import deepseek_llm

warnings.filterwarnings("ignore", category=UserWarning, module="pydantic.main")


# =============================================================================
# Context定义
# 说明：定义传递给Agent的用户上下文
# =============================================================================

class UserContext(BaseModel):
    """
    用户上下文。

    Attributes:
        user_id: 用户的唯一标识符
        channel: 用户咨询渠道，如APP、Web、小程序
    """
    user_id: str = Field(description="用户的唯一标识符")
    channel: str = Field(description="用户咨询渠道，如: APP, Web, 小程序")


# =============================================================================
# 自定义状态
# 说明：用于会话级别的状态管理
# =============================================================================

class CustomerSessionState(AgentState):
    """
    客服会话状态。

    Attributes:
        current_order_id: 当前正在查询的订单号
    """
    current_order_id: str  # 当前正在查询的订单号


# =============================================================================
# 模拟数据
# 说明：实际应用中应连接真实数据库
# =============================================================================

MOCK_DATABASE = {
    "orders": {
        "order001": {"order_id": "order001", "status": "已发货", "product": "智能手机"},
        "order002": {"order_id": "order002", "status": "待支付", "product": "智能手表"},
    }
}


# =============================================================================
# 工具1：查询订单状态
# =============================================================================

@tool
def query_order_status(order_id: str, runtime: ToolRuntime) -> Command:
    """
    查询用户订单状态。

    Args:
        order_id: 订单ID
        runtime: 运行时对象

    Returns:
        Command对象，更新状态和返回消息
    """
    order_info = MOCK_DATABASE["orders"].get(order_id)

    if not order_info:
        return Command(update={
            "messages": [ToolMessage(
                content=f"错误：订单 [{order_id}] 不存在",
                tool_call_id=runtime.tool_call_id
            )]
        })

    # =================================================================
    # 更新当前订单ID到状态中
    # 说明：便于后续工具获取
    # =================================================================
    return Command(update={
        "current_order_id": order_id,
        "messages": [ToolMessage(
            content=f"订单 [{order_id}] 状态: {order_info['status']}, 商品: {order_info['product']}",
            tool_call_id=runtime.tool_call_id
        )]
    })


# =============================================================================
# 工具2：更新用户偏好
# =============================================================================

@tool
def update_user_preference(category: str, liked_item: str, runtime: ToolRuntime) -> str:
    """
    更新用户长期偏好。

    Args:
        category: 偏好类别
        liked_item: 喜欢的内容
        runtime: 运行时对象

    Returns:
        操作结果消息
    """
    user_id = runtime.context.user_id

    # =================================================================
    # 构建命名空间
    # 格式：user_{user_id}/preferences
    # =================================================================
    namespace = (f"user_{user_id}", "preferences")

    # 生成唯一ID
    key = str(uuid.uuid4())

    # 保存到长期记忆
    runtime.store.put(namespace, key, {"category": category, "liked_item": liked_item})

    return f"已成功将您的偏好记录到长期记忆: 喜欢 {category} 类的 {liked_item}。"


# =============================================================================
# 工具3：获取推荐
# =============================================================================

@tool
def get_recommendation(runtime: ToolRuntime) -> str:
    """
    获取用户推荐商品。

    综合考虑用户当前订单和历史偏好，生成个性化推荐。

    Args:
        runtime: 运行时对象

    Returns:
        推荐结果字符串
    """
    user_id = runtime.context.user_id
    current_order = runtime.state.get("current_order_id", "未知订单")
    namespace = (f"user_{user_id}", "preferences")

    # 查询用户偏好
    prefs = runtime.store.search(namespace)
    pref_list = [f"{p.value.get('category')}({p.value.get('liked_item')})" for p in prefs[-3:]]

    return f"基于用户当前的订单 [{current_order}] 和长期偏好 {pref_list if pref_list else '无'}，为用户推荐相关配件。"


# =============================================================================
# 错误处理中间件
# =============================================================================

@wrap_tool_call
def handle_tool_errors(request, handler):
    """
    工具错误处理中间件。

    捕获工具执行中的所有异常，返回友好的错误消息。
    """
    try:
        return handler(request)
    except Exception as e:
        return ToolMessage(
            content=f"调用工具错误:请稍后重试，错误信息：({str(e)})",
            tool_call_id=request.tool_call["id"]
        )


# =============================================================================
# 数据库连接配置
# =============================================================================

DB_URI = "mysql+pymysql://root:Kylin@1127@localhost:3306/langchain_db?charset=utf8mb4"

# =============================================================================
# 创建Agent
# =============================================================================

with (
    PyMySQLSaver.from_conn_string(DB_URI) as checkpointer,
    PyMySQLStore.from_conn_string(DB_URI) as store
):
    # =================================================================
    # 初始化数据库表
    # =================================================================
    checkpointer.setup()
    store.setup()

    # =================================================================
    # 创建Agent
    # 说明：组合多种中间件和功能
    # =================================================================
    agent = create_agent(
        model=deepseek_llm,
        tools=[query_order_status, update_user_preference, get_recommendation],
        system_prompt="""你是智能电商客服助手，具备回答用户咨询、查询订单状态、更新用户偏好和推荐商品功能。""",
        checkpointer=checkpointer,
        store=store,
        state_schema=CustomerSessionState,
        context_schema=UserContext,
        middleware=[
            # =================================================================
            # 消息摘要中间件
            # 说明：当消息数达到阈值时，自动生成摘要
            # 参数说明：
            #   - trigger: 触发条件（messages, 10）= 10条消息时触发
            #   - keep: 摘要后保留的消息数（messages, 5）= 保留最后5条
            # =================================================================
            SummarizationMiddleware(
                model=deepseek_llm,
                summary_prompt="请总结以下对话内容：{messages}",
                trigger=("messages", 10),
                keep=("messages", 5),
            ),
            handle_tool_errors
        ],
    )

    # =================================================================
    # 交互循环
    # =================================================================
    user_context = UserContext(user_id="customer_001", channel="Web")
    config = {"configurable": {"thread_id": "session_02"}}

    print("智能电商客服助手 - 输入 'quit' 退出")

    while True:
        user_input = input("[你]: ").strip()

        if user_input.lower() in ['quit', 'exit', '退出']:
            print("感谢你的咨询，再见！")
            break

        if not user_input:
            continue

        print("[客服助手]: ")

        # =================================================================
        # 流式输出
        # =================================================================
        for chunk in agent.stream(
                {"messages": {"role": "user", "content": user_input}},
                config=config,
                context=user_context
        ):
            for step, data in chunk.items():
                if step in ["model", "tools"]:
                    data["messages"][-1].pretty_print()

# =============================================================================
# 功能说明：使用wrap_tool_call中间件捕获和处理工具调用错误
# 使用场景：
# > - 防止工具异常导致整个Agent崩溃
# > - 将错误转换为用户友好的消息
# > - 实现重试逻辑
# # 版本说明：LangChain 1.0+ 中间件API
# # 注意事项：
# > 1.
# 中间件捕获所有工具执行异常
# > 2.
# 返回ToolMessage而非抛出异常
# > 3.
# 可以实现复杂的重试和降级逻辑
# # =============================================================================

import requests
from langchain.agents import create_agent
from langchain.agents.middleware import wrap_tool_call
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt.tool_node import ToolCallRequest
from init_llm import llm


# =============================================================================
# 工具定义
# 说明：模拟可能失败的API调用
# =============================================================================

@tool
def get_stock_price(symbol: str) -> str:
    """
    获取指定股票代码的当前价格。

    Args:
        symbol: 股票代码，如"TCEHY"（腾讯）、"AAPL"（苹果）

    Returns:
        股票价格信息字符串

    Raises:
        Exception: 网络错误或API不可用时抛出异常
    """
    print(f"调用股票查询工具: {symbol}")
    try:
        # =================================================================
        # 模拟可能失败的API调用
        # 说明：timeout=1秒模拟快速失败场景
        # 实际使用中应设置合理的超时时间
        # =================================================================
        response = requests.get(
            f"https://api.xxx.com/stocks/{symbol}",
            timeout=1
        )
        return f"股票 {symbol} 当前价格为 {response['price']}"
    except requests.exceptions.RequestException as e:
        # =================================================================
        # 异常处理
        # 说明：捕获网络相关异常，记录并重新抛出
        # 重新抛出可以让中间件统一处理
        # =================================================================
        print(f"查询股票数据失败: {str(e)}")
        raise Exception(f"查询股票数据失败: {str(e)}")


# =============================================================================
# 错误处理中间件
# 说明：捕获工具调用异常，返回友好的错误消息
# =============================================================================

@wrap_tool_call
def handle_tool_call_error(request: ToolCallRequest, handler):
    """
    工具调用错误处理中间件。

    捕获工具执行过程中的所有异常，并转换为用户友好的错误消息。
    这样做的好处：
    1. 防止Agent因异常中断
    2. 向用户提供可理解的错误信息
    3. 便于日志记录和问题追踪

    Args:
        request: 工具调用请求，包含：
            - tool_call: 工具调用信息（id、名称、参数）
        handler: 实际工具执行处理器

    Returns:
        ToolMessage: 正常返回或错误消息的ToolMessage

    错误处理策略：
        - 连接错误：提示稍后重试
        - 权限错误：提示联系管理员
        - 输入错误：提示检查参数
        - 其他错误：通用错误提示
    """
    print("request", request)

    try:
        # =================================================================
        # 执行工具调用
        # 说明：正常情况下返回工具执行结果
        # =================================================================
        return handler(request)
    except Exception as e:
        # =================================================================
        # 异常捕获
        # 说明：将异常转换为ToolMessage
        # 返回给Agent继续处理流程
        # =================================================================
        return ToolMessage(
            content=f"当前股票查询服务不可用，错误信息: {str(e)}",
            tool_call_id=request.tool_call["id"]  # 必须提供正确的tool_call_id
        )


# =============================================================================
# 创建带错误处理的Agent
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[get_stock_price],
    middleware=[handle_tool_call_error]  # 错误处理中间件
)

# =============================================================================
# 测试错误处理
# 由于API不存在，会触发异常
# 中间件捕获异常并返回友好提示
# =============================================================================

result = agent.invoke({"messages": [{"role": "user", "content": "查询TCEHY的股票价格"}]})
print(result["messages"][-1].content)

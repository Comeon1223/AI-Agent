# =============================================================================
# 功能说明：使用异步方式调用Agent
# 使用场景：
# > - FastAPI异步端点
# > - 需要同时处理多个请求
# > - 高并发Web服务
# # 版本说明：Python 3.7+，需要async/await支持
# # 注意事项：
# > 1.
# 需要在async函数中调用
# > 2.
# 使用asyncio.run()
# 执行顶层协程
# > 3.
# 适合I / O密集型场景
# =============================================================================

import asyncio
from langchain.agents import create_agent
from langchain.tools import tool
from init_llm import llm


@tool
def get_weather(city: str) -> str:
    """获取指定城市的天气信息。"""
    weather_data = {"北京": "晴朗，15°C", "上海": "多云，18°C"}
    return f"{city}的天气：{weather_data.get(city, '信息暂缺')}"


@tool
def get_scenic_spots(city: str, interest_type: str = "通用") -> str:
    """根据兴趣类型推荐城市景点"""
    return f"{city}景点推荐：故宫、长城"


# =============================================================================
# 异步Agent调用函数
# =============================================================================

async def async_query():
    """
    异步查询示例。

    演示如何在异步上下文中调用Agent。
    """
    # 创建Agent
    agent = create_agent(
        model=llm,
        tools=[get_weather, get_scenic_spots],
        system_prompt="你是一个专业的旅行规划助手",
    )

    # =================================================================
    # 使用ainvoke异步调用
    # 说明：aiQuery不阻塞，可以并发执行其他任务
    # =================================================================
    response = await agent.ainvoke({
        "messages": [{"role": "user", "content": "请帮我查询北京的天气信息"}]
    })

    print("请求已发送，继续执行后续步骤")
    return response


# =============================================================================
# 执行异步函数
# =============================================================================

if __name__ == "__main__":
    response = asyncio.run(async_query())
    print(response['messages'][-1].content)

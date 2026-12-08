# =============================================================================
# 功能说明：使用create_agent创建最简单的AI智能体
# 使用场景：
# > - 需要工具调用能力的对话助手
# > - 简单的问答机器人
# > - 入门级Agent开发示例
# # 版本说明：LangChain 1.0+ 新增API
# # 注意事项：
# > 1.
# create_agent返回的是可调用的Agent对象
# > 2.
# tools参数可以为空列表
# > 3.
# system_prompt定义Agent角色和行为
# # =============================================================================
import os
# from dotenv import load_dotenv
# load_dotenv(override=True)
from langchain.agents import create_agent
from langchain_core.tools import tool
from init_llm import llm

# =============================================================================
# 装饰器：@tool
# 功能：将普通函数转换为Agent可调用的工具
# 参数说明：
# > - name: 工具名称（可选，默认使用函数名）
# > - description: 工具描述（Agent决定是否调用的重要依据）
# > - args_schema: 参数Schema（可选，用于复杂参数）

# =============================================================================

@tool
def get_weather(location: str) -> str:
    """
    获取指定位置的天气信息。

    这是一个简单的天气查询工具，返回指定城市的天气状况。

    Args:
        location: 城市名称，如"北京"、"上海"、"东京"等

    Returns:
        格式化的天气信息字符串

    Example:
        # >>> get_weather("北京")
        "北京天气：晴朗，25°C"
    """
    return f"天气信息：{location}的天气是晴朗的"

# =============================================================================
# 创建Agent
# 函数：create_agent
# 参数说明：
# > - model: 底层使用的语言模型（必填）
# > - tools: 可用工具列表（可选，默认空）
# > - system_prompt: 系统提示词（可选）
# > - middleware: 中间件列表（可选）
# > - checkpointer: 检查点存储（可选，用于记忆）
# 返回值：Agent可调用对象
# =============================================================================
# DEEPSEEK_API_KEY = os.getenv("RAG_LLM_API_KEY")           # DeepSeek API密钥
# DEEPSEEK_BASE_URL = os.getenv("RAG_LLM_BASE_URL")        # DeepSeek API端点
# MODEL_NAME = os.getenv("RAG_LLM_MODEL")            # DeepSeek 模型名称
agent = create_agent(
    model=llm,  # 底层模型
    tools=[get_weather],  # 可用工具
    system_prompt="你是一个天气助手，你可以帮助用户获取指定位置的天气信息。",
)

# =============================================================================
# 调用Agent
# 方法：invoke
# 参数：
# > - input: 输入字典，必须包含
# "messages"
# 键
# > - messages格式：可以是字典列表或消息对象列表
# 返回值：包含执行结果的字典，messages中包含完整对话历史
# =============================================================================

resp = agent.invoke({"messages": [{"role": "user", "content": "北京的天气"}]})

# =============================================================================
# 响应结构说明
# resp 是一个字典，包含：
# > - messages: 消息列表，包含完整对话历史
# > - 其他状态字段（如有自定义状态）
# # messages列表项类型：
# > - HumanMessage: 用户消息
# > - AIMessage: 模型回复
# > - ToolMessage: 工具调用结果
# =============================================================================
print(resp)
# =============================================================================
# 功能说明：使用中间件实现根据对话状态动态选择模型
# 使用场景：
# > - 需要根据上下文复杂度选择模型
# > - 实现成本优化策略
# > - A / B测试不同模型效果
# # 版本说明：LangChain 1.0+ 中间件API
# # 注意事项：
# > 1.
# 中间件在模型调用前后执行
# > 2.
# 可以修改请求和响应
# > 3.
# 中间件顺序很重要
# =============================================================================

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call, ModelResponse, ModelRequest
from langchain.chat_models import init_chat_model
from langchain_core.tools import tool
from init_llm import llm
# from env_utils import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DASHSCOPE_API_KEY, DASHSCOPE_BASE_URL


# =============================================================================
# 工具定义
# 两个简单的查询工具
# =============================================================================

@tool
def get_current_location() -> str:
    """获取当前位置。"""
    return "当前位置为北京市。"


@tool
def get_weather(city: str) -> str:
    """获取指定城市的天气信息。"""
    return f"{city}的天气为晴朗，25°C。"


# =============================================================================
# 基础模型配置
# 说明：用于简单查询的轻量级模型
# =============================================================================
# basic_model = init_chat_model(
#     model="deepseek-chat",
#     model_provider="deepseek",
#     api_key=DEEPSEEK_API_KEY,
#     base_url=DEEPSEEK_BASE_URL,
# )

# =============================================================================
# 高级模型配置
# 说明：用于复杂查询的高性能模型
# =============================================================================
# advanced_model = init_chat_model(
#     model="qwen-plus",  # 通义千问plus
#     model_provider="openai",
#     api_key=DASHSCOPE_API_KEY,
#     base_url=DASHSCOPE_BASE_URL,
# )

# =============================================================================
# 动态模型选择中间件
# 装饰器：@wrap_model_call
# 功能：在模型调用前/后执行自定义逻辑
# 参数说明：
# > - request: ModelRequest对象，包含请求信息
# > - handler: 实际的模型调用处理器


# 返回值：ModelResponse对象
# =============================================================================

@wrap_model_call
def dynamic_model_selection(request: ModelRequest, handler) -> ModelResponse:
    """
    动态模型选择中间件。

    根据对话状态（消息数量）自动选择合适的模型：
    - 消息数 < 3：使用基础模型（简单查询）
    - 消息数 >= 3：使用高级模型（复杂对话）

    Args:
        request: 模型请求对象，包含：
            - state: 包含messages等状态信息
        handler: 模型调用处理器

    Returns:
        ModelResponse: 模型响应对象

    使用场景：
        - 成本敏感的项目（简单问题用便宜模型）
        - 需要差异化服务质量的项目
        - 实现渐进式复杂度的对话系统
    """
    print("request : ", request)

    # =================================================================
    # 获取当前对话的消息数量
    # 说明：通过request.state访问状态
    # messages包含完整的对话历史
    # =================================================================
    message_count = len(request.state['messages'])

    # =================================================================
    # 根据条件选择模型
    # 策略说明：
    #   - 初始对话（< 3条消息）使用基础模型
    #   - 复杂对话（>= 3条消息）使用高级模型
    # 实际项目中可根据业务逻辑调整策略
    # =================================================================
    if message_count < 3:
        model = llm
        print(f"使用基础模型 (消息数: {message_count})")
    else:
        model = llm
        print(f"使用高级模型 (消息数: {message_count})")

    # =================================================================
    # 执行模型调用
    # request.override(model=model) 创建新的请求，使用指定的模型
    # handler() 执行实际的模型调用
    # =================================================================
    return handler(request.override(model=model))


# =============================================================================
# 创建带中间件的Agent
# 说明：middleware参数传入中间件列表
# 中间件按照列表顺序执行
# =============================================================================

agent = create_agent(
    model=llm,  # 默认模型（会被中间件覆盖）
    tools=[get_current_location, get_weather],
    middleware=[dynamic_model_selection],  # 动态模型选择中间件
)

# =============================================================================
# 测试动态模型选择
# 第一次调用：消息数=2（system + user），使用基础模型
# =============================================================================
response = agent.invoke({"messages": [
    {"role": "system", "content": "你是一个天气助手"},
    {"role": "user", "content": "我现在在的位置天气如何？"}
]})
print(response)

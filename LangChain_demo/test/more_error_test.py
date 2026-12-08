# =============================================================================
# 功能说明：演示分层错误处理，根据异常类型提供不同的用户提示
# 使用场景：
# > - 需要区分不同错误类型的场景
# > - 提供精准的错误恢复指导
# > - 企业级应用的质量保证
# # 版本说明：LangChain 1.0+
# # 注意事项：
# > 1.
# 异常类型应覆盖所有可能的错误
# > 2.
# 提示信息应具有可操作性
# > 3.
# 关键错误应记录日志便于排查
# =============================================================================

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_tool_call
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool, ToolException
from pydantic import BaseModel
from init_llm import llm
import json
import random

# =============================================================================
# 模拟数据
# 说明：简单的内存数据库用于演示
# =============================================================================

TICKET_DATABASE = {
    "T001": {"title": "登录问题", "status": "处理中", "assignee": "张三"},
    "T002": {"title": "支付失败", "status": "已解决", "assignee": "李四"},
    "T003": {"title": "页面加载慢", "status": "待处理", "assignee": "王五"}
}


# =============================================================================
# 工具1：查询工单
# 说明：模拟50%概率的连接失败
# =============================================================================

@tool
def query_ticket(ticket_id: str) -> str:
    """
    根据工单ID查询工单详情。

    Args:
        ticket_id: 工单ID，如T001、T002

    Returns:
        工单详情的JSON字符串

    Raises:
        ConnectionError: 数据库连接超时时抛出
        ToolException: 工单不存在时抛出
    """
    # 模拟网络不稳定：50%概率失败
    if random.random() < 0.5:
        raise ConnectionError("数据库连接超时，请稍后重试")

    if ticket_id not in TICKET_DATABASE:
        raise ToolException(f"工单ID {ticket_id} 不存在")

    return json.dumps(TICKET_DATABASE[ticket_id], ensure_ascii=False, indent=2)


# =============================================================================
# 工具2：更新工单状态
# 说明：模拟权限检查失败
# =============================================================================

@tool
def update_ticket_status(ticket_id: str, new_status: str) -> str:
    """
    更新工单状态。

    Args:
        ticket_id: 工单ID
        new_status: 新状态，可选值：待处理、处理中、已解决、已关闭

    Returns:
        更新成功的确认消息

    Raises:
        ToolException: 工单不存在或状态值无效时抛出
        PermissionError: 权限不足时抛出（模拟20%概率）
    """
    valid_statuses = ["待处理", "处理中", "已解决", "已关闭"]

    if ticket_id not in TICKET_DATABASE:
        raise ToolException(f"工单ID {ticket_id} 不存在")

    if new_status not in valid_statuses:
        raise ToolException(f"状态必须是: {', '.join(valid_statuses)}")

    # 模拟权限检查失败
    if random.random() < 0.2:
        raise PermissionError("权限不足：只有管理员可以关闭工单")

    TICKET_DATABASE[ticket_id]["status"] = new_status
    return f"工单 {ticket_id} 状态已更新为: {new_status}"


# =============================================================================
# 分层错误处理中间件
# 说明：根据不同异常类型提供不同的处理策略
# =============================================================================

@wrap_tool_call
def intelligent_error_handler(request, handler):
    """
    智能错误处理中间件。

    根据错误类型返回不同的指导信息，帮助用户了解发生了什么问题以及如何解决。

    错误分类：
    1. ConnectionError - 系统暂时繁忙
    2. PermissionError - 权限限制
    3. ToolException - 输入验证失败
    4. 其他异常 - 未知错误

    Args:
        request: 工具调用请求
        handler: 工具执行处理器

    Returns:
        ToolMessage: 包含错误信息的工具消息
    """
    try:
        return handler(request)
    except ConnectionError as e:
        # =================================================================
        # 连接错误处理
        # 说明：网络或数据库暂时不可用
        # 建议：稍后重试
        # =================================================================
        return ToolMessage(
            content=f"系统暂时繁忙：{str(e)}。建议您稍后重试此操作。",
            tool_call_id=request.tool_call["id"]
        )
    except PermissionError as e:
        # =================================================================
        # 权限错误处理
        # 说明：用户没有执行此操作的权限
        # 建议：联系管理员
        # =================================================================
        return ToolMessage(
            content=f"权限限制：{str(e)}。如需执行此操作，请联系管理员。",
            tool_call_id=request.tool_call["id"]
        )
    except ToolException as e:
        # =================================================================
        # 工具异常处理
        # 说明：通常是输入参数验证失败
        # 建议：检查输入
        # =================================================================
        return ToolMessage(
            content=f"输入验证失败：{str(e)}。请检查输入参数是否正确。",
            tool_call_id=request.tool_call["id"]
        )
    except Exception as e:
        # =================================================================
        # 通用异常处理
        # 说明：捕获所有未预料的异常
        # 建议：技术团队介入
        # =================================================================
        return ToolMessage(
            content=f"意外错误：{str(e)}。技术团队已收到通知，请稍后重试。",
            tool_call_id=request.tool_call["id"]
        )


# =============================================================================
# 创建Agent
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[query_ticket, update_ticket_status],
    middleware=[intelligent_error_handler],
    system_prompt="你是企业客服工单系统助手"
)

# =============================================================================
# 测试各种错误场景
# =============================================================================

test_cases = [
    "查询工单T999的详情",  # 不存在的工单ID -> ToolException
    "把工单T001状态更新为完结状态",  # 无效状态 -> ToolException
    "查询工单T001的详情",  # 正常查询（可能触发ConnectionError）
]

for query in test_cases:
    response = agent.invoke({"messages": [{"role": "user", "content": query}]})
    print(f"用户查询: {query}")
    print(f"助手回复: {response['messages'][-1].content}")
    print("-" * 50)

# =============================================================================
# 功能说明：使用Pydantic BaseModel定义复杂工具参数
# 使用场景：
# > - 多参数组合查询
# > - 需要参数验证的场景
# > - 需要提供默认值和可选参数的查询
# # 版本说明：需要安装pydantic
# # 注意事项：
# > 1.
# BaseModel子类定义参数结构
# > 2.
# Field()
# 添加元信息和描述
# > 3. @ field_validator进行自定义验证
# =============================================================================

import json
from typing import Optional, Literal
from langchain.agents import create_agent
from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator
from init_llm import llm


# =============================================================================
# Pydantic Schema定义
# 说明：使用类定义参数结构，支持复杂的验证逻辑
# =============================================================================

class QueryTicketsSchema(BaseModel):
    """
    工单查询参数Schema。

    该类定义工单查询工具的参数结构，支持多种过滤条件组合。

    Attributes:
        ticket_id: 工单ID，精确匹配
        assigner: 分配人姓名，精确匹配
        status: 工单状态，可选值：open/resolved/closed
        priority: 优先级，可选值：low/medium/high

    使用示例:
        >>> schema = QueryTicketsSchema(status="open", priority="high")
        >>> # 查询所有状态为open且优先级为high的工单
    """

    # =================================================================
    # 参数定义
    # Field参数说明：
    #   - default: 默认值（None表示可选参数）
    #   - description: 参数描述（Agent据此理解参数含义）
    # =================================================================
    ticket_id: Optional[str] = Field(
        default=None,
        description="工单ID"
    )
    assigner: Optional[str] = Field(
        default=None,
        description="工单分配人"
    )
    status: Optional[Literal["open", "resolved", "closed"]] = Field(
        default=None,
        description="工单状态,open(待处理),resolved(已处理),closed(已关闭)"
    )
    priority: Optional[Literal["low", "medium", "high"]] = Field(
        default=None,
        description="工单优先级,low(低),medium(中),high(高)"
    )

    # =================================================================
    # 参数验证器
    # 说明：在参数传递给函数前进行预处理
    # 可以进行格式化、转换、验证等操作
    # =================================================================
    @field_validator("ticket_id")
    def validate_ticket_id(cls, v):
        """
        自动将ticket_id转为大写。

        确保输入的ticket_id格式统一，避免大小写不一致导致的查询问题。

        Args:
            v: 输入的ticket_id值

        Returns:
            转为大写后的ticket_id（如果非空）
        """
        return v.upper() if v else None


# =============================================================================
# 使用Schema的工具定义
# args_schema参数：指定参数验证Schema
# =============================================================================

@tool(args_schema=QueryTicketsSchema)
def query_tickets(
        ticket_id: str = None,
        assigner: str = None,
        status: str = None,
        priority: str = None
) -> str:
    """
    根据条件查询工单详细信息。

    支持多条件组合查询，所有参数都是可选的，不传参返回所有工单。

    Args:
        ticket_id: 工单ID（精确匹配）
        assigner: 分配人姓名（精确匹配）
        status: 工单状态（open/resolved/closed）
        priority: 优先级（low/medium/high）

    Returns:
        JSON格式的工单列表，包含总数和详情

    Example:
        >>> query_tickets(assigner="张三", priority="high")
        '{"total_count": 2, "tickets": [...]}'
    """
    # 模拟工单数据库
    mock_tickets_db = [
        {
            "ticket_id": "TK2025012001",
            "assigner": "张三",
            "title": "登录页面加载缓慢",
            "status": "open",
            "priority": "low"
        },
        {
            "ticket_id": "TK2025012002",
            "assigner": "李四",
            "title": "用户头像上传失败",
            "status": "open",
            "priority": "medium"
        },
        {
            "ticket_id": "TK2025011901",
            "assigner": "张三",
            "title": "支付成功通知未发送",
            "status": "resolved",
            "priority": "high"
        },
    ]

    # =================================================================
    # 条件过滤
    # 策略：逐层筛选，保留满足所有条件的记录
    # =================================================================
    filtered_tickets = mock_tickets_db

    if ticket_id:
        filtered_tickets = [t for t in filtered_tickets if t["ticket_id"] == ticket_id]
    if assigner:
        filtered_tickets = [t for t in filtered_tickets if t["assigner"] == assigner]
    if status:
        filtered_tickets = [t for t in filtered_tickets if t["status"] == status]
    if priority:
        filtered_tickets = [t for t in filtered_tickets if t["priority"] == priority]

    # =================================================================
    # 返回结果
    # 说明：使用JSON格式便于前端解析
    # ensure_ascii=False: 保留中文
    # indent=2: 格式化输出，便于调试
    # =================================================================
    if not filtered_tickets:
        return "没有找到任何工单"

    return json.dumps({
        "total_count": len(filtered_tickets),
        "tickets": filtered_tickets
    }, ensure_ascii=False, indent=2)


# =============================================================================
# 创建Agent并测试
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[query_tickets],
    system_prompt="你是一个工单查询助手"
)

result = agent.invoke({
    "messages": [{"role": "user", "content": "请帮我查询一下张三负责的优先级别为高的工单信息"}]
})
print(result["messages"][-1].content)

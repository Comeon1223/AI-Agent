# =============================================================================
# 功能说明：使用JSONSchema定义工具参数
# 使用场景：
# >   - 追求简洁的参数定义
# >   - 需要OpenAPI兼容的场景
# >   - 简单参数结构的工具
# # 版本说明：LangChain核心功能
# # 注意事项：
# >   1. JSONSchema是声明式的，适合简单参数
# >   2. 复杂验证逻辑需要额外处理
# >   3. 部分IDE可能不支持JSONSchema的自动补全
# =============================================================================

from langchain.agents import create_agent
from langchain_core.tools import tool
from init_llm import deepseek_llm

# =============================================================================
# JSONSchema定义
# 说明：使用字典格式定义参数结构
# 遵循JSON Schema规范
# =============================================================================

query_ticket_jsonschema = {
    "type": "object",                           # 类型：对象
    "properties": {                             # 属性定义
        "ticket_id": {
            "type": "string",
            "description": "工单ID"
        },
        "assigner": {
            "type": "string",
            "description": "工单分配人"
        },
        "status": {
            "type": "string",
            "enum": ["open", "resolved", "closed"],  # 枚举值限制
            "description": "工单状态"
        },
        "priority": {
            "type": "string",
            "enum": ["low", "medium", "high"],
            "description": "工单优先级"
        }
    },
    "required": []                              # 必填参数列表（空表示全部可选）
}

@tool(args_schema=query_ticket_jsonschema)
def query_tickets(
        ticket_id: str = None,
        assigner: str = None,
        status: str = None,
        priority: str = None
) -> str:
    """根据条件查询工单详细信息"""
    # 实现代码...

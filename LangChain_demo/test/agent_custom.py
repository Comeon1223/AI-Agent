# =============================================================================
# 功能说明：演示@tool装饰器的两种用法
# 使用场景：
# > - 简单工具：直接使用 @ tool
# > - 复杂工具：需要详细文档的用 @ tool(name, description)
# # 版本说明：LangChain核心功能
# # 注意事项：
# > 1.
# 工具的description非常重要，影响Agent选择
# > 2.
# 应提供清晰的参数说明
# > 3.
# docstring会被自动用作工具描述（除非手动指定）
# =============================================================================

from langchain.agents import create_agent
from langchain_core.tools import tool
from init_llm import llm


# =============================================================================
# 简单工具示例
# 说明：@tool直接装饰函数，函数名和docstring作为工具名和描述
# =============================================================================

@tool
def get_weather(location: str) -> str:
    """
    获取指定位置的天气信息。

    Args:
        location: 城市名称

    Returns:
        天气信息字符串
    """
    return f"{location}的天气是晴朗的"


# =============================================================================
# 带完整文档的工具示例
# 说明：使用@tool(name, description)显式指定工具信息
# =============================================================================

@tool("get_employee_info", description="根据员工ID查询员工的姓名、部门、职务和邮箱。")
def get_employee_info(employee_id: str) -> str:
    """
    根据员工ID查询员工的详细信息。

    该工具从企业数据库中查询员工的基本信息，包括姓名、部门、职务和邮箱。

    Args:
        employee_id: 员工唯一标识符，格式为E开头的编号，如E001、E002

    Returns:
        包含员工完整信息的格式化字符串，格式如下：
        "员工ID {id} 的信息如下：姓名 - {name}，部门 - {dept}，职务 - {pos}，邮箱 - {email}"

    Raises:
        当员工ID不存在时，返回友好的错误提示

    Example:
        >>> get_employee_info("E001")
        "员工ID E001 的信息如下：姓名 - 张三，部门 - 技术部，职务 - 高级软件工程师，邮箱 - zhangsan@company.com"
    """
    # 模拟员工数据库
    mock_employee_database = {
        "E001": {
            "name": "张三",
            "department": "技术部",
            "position": "高级软件工程师",
            "email": "zhangsan@company.com"
        },
        "E002": {
            "name": "李四",
            "department": "市场部",
            "position": "市场经理",
            "email": "lisi@company.com"
        },
        "E003": {
            "name": "王五",
            "department": "人力资源部",
            "position": "招聘专员",
            "email": "wangwu@company.com"
        }
    }

    # =================================================================
    # 查询员工记录
    # 使用dict.get()安全访问，避免KeyError
    # =================================================================
    employee_record = mock_employee_database.get(employee_id)

    if employee_record:
        # =================================================================
        # 格式化返回信息
        # 说明：清晰分隔各字段，便于前端展示
        # =================================================================
        return f"员工ID {employee_id} 的信息如下：姓名 - {employee_record['name']}，部门 - {employee_record['department']}，职务 - {employee_record['position']}，邮箱 - {employee_record['email']}"
    else:
        return f"员工ID {employee_id} 不存在"


# =============================================================================
# 创建Agent并测试工具
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[get_employee_info],
    system_prompt="你是一个员工信息查询助手"
)

result = agent.invoke({"messages": [{"role": "user", "content": "查询员工ID E001 的信息"}]})
print(result["messages"][-1].content)

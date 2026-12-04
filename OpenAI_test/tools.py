"""可复用的 Agent 工具集合。

这里只放普通 Python 函数（纯逻辑），docstring 和类型注解会被两种模式共用：

  - react_agent.py  手搓 ReAct，直接从 TOOL_REGISTRY 取函数调用
  - ai_agent.py     openai-agents SDK，用 function_tool() 包装

新增工具三步：
  1. 写一个普通函数，docstring 说清用途
  2. 登记到 TOOL_REGISTRY
  3. 在 TOOL_EXAMPLES 里给一个调用示例（ReAct 的 prompt 要用）
"""


def get_weather(city: str) -> str:
    """查询指定城市的天气，返回天气状况和气温。"""
    # 示例数据，真实项目里换成天气 API 调用
    return f"{city}今天晴，26度"


def calculator(expression: str) -> str:
    """计算数学表达式，支持 + - * / ( ) 和小数。"""
    # 只允许数字和基本运算符，避免执行任意代码
    allowed = set("0123456789+-*/(). ")
    if not set(expression) <= allowed:
        return "计算失败：表达式只允许数字和 + - * / ( ) 运算符"

    try:
        result = eval(expression, {"__builtins__": {}}, {})
    except Exception as exc:
        return f"计算失败：{exc}"

    if isinstance(result, float) and result.is_integer():
        return str(int(result))
    return str(result)


def ask_fruit_unit_price(fruit: str) -> str:
    """查询水果单价（元/公斤）。支持 apple / banana / orange 及中文名。"""
    prices = {
        "apple": 10, "banana": 6, "orange": 8,
        "苹果": 10, "香蕉": 6, "橙子": 8,
    }
    key = fruit.strip().casefold()
    if key in prices:
        return f"{fruit} 单价 {prices[key]} 元/公斤"
    return f"{fruit} 单价 20 元/公斤（默认价）"


# 工具注册表：名字 -> 函数，ReAct 引擎按名字查找
TOOL_REGISTRY = {
    "get_weather": get_weather,
    "calculator": calculator,
    "ask_fruit_unit_price": ask_fruit_unit_price,
}

# 每个工具的调用示例，用于生成 ReAct 的 prompt 说明
TOOL_EXAMPLES = {
    "get_weather": "北京",
    "calculator": "3 * 10 + 2 * 6",
    "ask_fruit_unit_price": "apple",
}

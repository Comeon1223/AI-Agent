"""SDK 版 Agent：工具由 agents SDK 自动调度。

和 react_agent.py 的区别：
  - react_agent.py  手搓 Thought/Action/Observation 循环，能看到每一步推理
  - ai_agent.py     交给 Runner 内部循环，代码更短，但推理过程不透明

两者共用 tools.py 里同一份工具函数。
"""

from agents import Agent, Runner, function_tool

import config
import tools

# 把普通函数包装成 SDK 的 FunctionTool（docstring 会自动变成工具描述）
sdk_tools = [function_tool(fn) for fn in tools.TOOL_REGISTRY.values()]

config.setup_agents()

agent = Agent(
    name="assistant",
    instructions=(
        "你是一个有用的助手。"
        "回答天气问题必须调用 get_weather；"
        "遇到数学计算必须调用 calculator；"
        "查询水果单价必须调用 ask_fruit_unit_price。"
    ),
    model=config.DEFAULT_MODEL,
    model_settings=config.model_settings(),
    tools=sdk_tools,
)

result = Runner.run_sync(agent, "3公斤苹果和2公斤香蕉一共多少钱？")
print(result.final_output)

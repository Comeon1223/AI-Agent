# =============================================================================
# 功能说明：使用get_stream_writer实现自定义流式输出
# 使用场景：
# > - 工具执行进度展示
# > - 多数据类型同时流式输出
# > - 自定义UI组件的数据推送
# # 版本说明：LangGraph配置API
# # 注意事项：
# > 1.
# get_stream_writer()
# 需要在工具执行上下文中调用
# > 2.
# 可以输出任意结构的数据
# > 3.
# 配合agent.stream()
# 的stream_mode使用
# =============================================================================

import time
from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.config import get_stream_writer
from init_llm import llm


@tool
def generate_sales_report() -> str:
    """
    生成销售报告。

    该工具演示如何使用get_stream_writer输出自定义进度信息。
    """
    # =================================================================
    # 获取流式写入器
    # 说明：writer可以在工具执行过程中输出数据
    # 可以是任意结构的数据（字典、字符串等）
    # =================================================================
    writer = get_stream_writer()

    # 输出开始状态
    writer({"type": "生成销售报告", "message": "开始生成销售报告"})
    time.sleep(1)

    writer({"type": "生成销售报告", "message": "销售报告生成了 25%"})
    time.sleep(1)

    writer({"type": "生成销售报告", "message": "销售报告生成了 50%"})
    time.sleep(1)

    writer({"type": "生成销售报告", "message": "销售报告生成了 75%"})
    time.sleep(1)

    writer({"type": "生成销售报告", "message": "销售报告生成了 100%"})


@tool
def generate_inventory_report() -> str:
    """生成库存报告"""
    writer = get_stream_writer()

    writer("开始生成库存报告")
    time.sleep(1)
    writer("库存报告生成了 25%")
    time.sleep(1)
    writer("库存报告生成了 50%")
    time.sleep(1)
    writer("库存报告生成了 75%")
    time.sleep(1)
    writer("库存报告生成了 100%")


# =============================================================================
# 创建Agent
# =============================================================================

agent = create_agent(
    model=llm,
    tools=[generate_sales_report, generate_inventory_report]
)

# =============================================================================
# 流式调用并处理自定义输出
# stream_mode: ["custom", "updates"]
# 说明：
# > - "custom": 捕获工具中writer()
# 的输出
# > - "updates": 捕获Agent状态的更新
# =============================================================================

for chunk in agent.stream(
        {"messages": [{"role": "user", "content": "生成销售报告和库存报告"}]},
        stream_mode=["custom", "updates"]
):
    print(chunk)
    print("-" * 50)

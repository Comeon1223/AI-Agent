import unittest
from typing import TypedDict,Annotated
from urllib import response

from langgraph.graph import StateGraph,START,END
from langgraph.graph.message import add_messages

from init_llm  import deepseek_llm
#定义状态结构,必须继承typedict
class State(TypedDict):
    messages: Annotated[list,add_messages]  #消息列表，消息会追加
    revision_count:int  #修改次数


#节点1写初稿
def write_draft(state: State):
    prompt1 = "请写一篇关于人工智能的的简短介绍，200字左右"
    response1 = deepseek_llm.invoke(prompt1)
    return {"messages":[response1],"revision_count":0}


# 节点2：检查质量
def check_quality(state: State):
    last_message = state["messages"][-1].content
    # 让 AI 判断是否需要修改
    review_prompt = f"""
    以下是一篇AI生成的文章：
    {last_message}

    请判断：文章是否流畅、无语法错误、内容完整？
    如果满意，回答 'GOOD'；如果不满意，指出具体问题。
    """
    review = deepseek_llm.invoke(review_prompt)
    return {"messages": [review]}

# 节点3：修改文章
def revise_article(state: State):
    # 获取原始文章和修改意见
    original = state["messages"][-2].content  # 倒数第二条是原文
    feedback = state["messages"][-1].content  # 最后一条是反馈

    revise_prompt = f"""
    原文：
    {original}

    修改意见：
    {feedback}

    请根据意见重写文章：
    """
    revised = deepseek_llm.invoke(revise_prompt)
    new_count = state["revision_count"] + 1
    return {"messages": [revised], "revision_count": new_count}



# 创建图
workflow = StateGraph(State)

# 添加节点
workflow.add_node("write", write_draft)
workflow.add_node("check", check_quality)
workflow.add_node("revise", revise_article)

# 设置起点
workflow.add_edge(START, "write")
# 固定跳转：写完直接检查
workflow.add_edge("write", "check")


# 定义路由函数：输入是 State，输出是下一个节点名
def route_check_result(state: State) -> str:
    last_message = state["messages"][-1].content
    if "GOOD" in last_message.upper():
        return "end"      # 满意就结束
    elif state["revision_count"] >= 2:
        return "end"      # 修改超过2次也强制结束
    else:
        return "revise"   # 否则继续修改

# 添加条件边：从 "check" 节点出发，根据 route_check_result 决定去哪
workflow.add_conditional_edges(
    "check",
    route_check_result,
    {
        "revise": "revise",
        "end": END
    }
)

# 编译图（必须调用！）
app = workflow.compile()

# 运行！初始状态可以为空
result = app.invoke({"messages": [], "revision_count": 0})

# 打印最终结果
print("最终文章：")
print(result["messages"][-1].content)
print(f"总共修改了 {result['revision_count']} 次")


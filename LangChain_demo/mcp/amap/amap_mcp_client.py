import asyncio
import os
from tabnanny import verbose

from click import prompt
from langchain_classic.agents import initialize_agent, AgentType
from langchain_classic.chains.summarize.map_reduce_prompt import prompt_template
from langchain_core.prompts import ChatMessagePromptTemplate, PromptTemplate
from langchain_mcp_adapters.client import  MultiServerMCPClient
from langchain_community.agent_toolkits import FileManagementToolkit
from init_llm import deepseek_llm

file_tools_kites = FileManagementToolkit(root_dir="D:/code/AI-Agent/LangChain_demo/mcp/amap")
# print(os.getenv("ROOT_DIR"))
file_tools = file_tools_kites.get_tools()
print(file_tools)
async def create_amap_mcp_client():
    api_key = "aea967a15a5cb958b9e27251fb09ae59"
    mcp_config={
        "amap": {
            "url": f"https://mcp.amap.com/mcp?key={api_key}",
            "transport": "streamable_http",
        }
    }
    client = MultiServerMCPClient(mcp_config)
    print(client)
    toos =await client.get_tools()
    print(toos)
    return toos,client
async def create_agent():
    tools,client =await create_amap_mcp_client()
    agent = initialize_agent(
        llm = deepseek_llm,
        tools = tools+file_tools,
        agent = AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
        verbose = True,
    )
    prompt_template = PromptTemplate.from_template("你是一个智能，可以调用高德MCP工具。\n\n问题{input}:")
    prompt = prompt_template.format(input="""
    目标：
    -明天上午10点我要从北京南站到北京西站
    -线路选择公交或地铁
    -考虑出行路线，及天气状况
    要求:
    -制作网页来显示位置和路线，输出一个html并且html文件保存到"D:/code/AI-Agent/LangChain_demo/mcp/amap"目录下
    -网页简单美观的页面风格
    -行程规划要在高德APP中展示，并集成到H5页面
    """)
    print(prompt)
    res =await agent.ainvoke(prompt)
    print(res)
    return res

asyncio.run(create_agent())
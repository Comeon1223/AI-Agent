import asyncio
import sys
from tabnanny import verbose

from langchain_classic.agents import initialize_agent, AgentType
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_protocol import AgentTreeNode
from mcp import ClientSession, StdioServerParameters, stdio_client

from init_llm import deepseek_llm
async def mcp_stdio_client():
    server_parameters = StdioServerParameters(
        command=sys.executable,
        args=["D:/code/AI-Agent/LangChain_demo/mcp/stdio/mcp_stdio_server.py"],
    )
    async with stdio_client(server_parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await load_mcp_tools(session)
            print(tools)
            agent = initialize_agent(
                llm=deepseek_llm,
                tools=tools,
                agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
                verbose = True,
            )
            resp = await agent.ainvoke("1+1*5 =?")
            return resp

asyncio.run(mcp_stdio_client())

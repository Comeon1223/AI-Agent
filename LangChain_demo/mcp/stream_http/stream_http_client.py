"""Streamable HTTP 传输的 MCP 客户端。

使用步骤：
    1. 先运行 stream_http_server.py
    2. 再运行本脚本
"""

import asyncio

from langchain_mcp_adapters.client import MultiServerMCPClient


async def main():
    client = MultiServerMCPClient(
        {
            "stream-http-demo": {
                "url": "http://127.0.0.1:8001/mcp",
                "transport": "streamable_http",
            }
        }
    )

    tools = await client.get_tools()
    print("可用工具:", [tool.name for tool in tools])

    add_tool = next(tool for tool in tools if tool.name == "add")
    result = await add_tool.ainvoke({"a": 3, "b": 5})
    print("add(3, 5) =", result)

    greet_tool = next(tool for tool in tools if tool.name == "greet")
    result = await greet_tool.ainvoke({"name": "LangChain"})
    print("greet('LangChain') =", result)


if __name__ == "__main__":
    asyncio.run(main())

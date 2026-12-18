"""Streamable HTTP 传输的 MCP 服务端。

启动后监听 http://127.0.0.1:8001/mcp
客户端所有请求都发到这个单一端点（POST），响应可以是 JSON 或事件流。
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("StreamHTTP-Demo", host="127.0.0.1", port=8001)


@mcp.tool()
def add(a: int, b: int) -> int:
    """两数相加"""
    return a + b


@mcp.tool()
def greet(name: str) -> str:
    """向指定名字打招呼"""
    return f"Hello, {name}! 这条消息来自 Streamable HTTP 服务端。"


if __name__ == "__main__":
    mcp.run("streamable-http")

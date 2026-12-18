"""SSE 传输的 MCP 服务端。

启动后监听 http://127.0.0.1:8000/sse
客户端通过 SSE 长连接接收服务端消息，通过 /messages/ 通道发送消息。
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("SSE-Demo", host="127.0.0.1", port=8000)


@mcp.tool()
def add(a: int, b: int) -> int:
    """两数相加"""
    return a + b


@mcp.tool()
def greet(name: str) -> str:
    """向指定名字打招呼"""
    return f"Hello, {name}! 这条消息来自 SSE 服务端。"


if __name__ == "__main__":
    mcp.run("sse")

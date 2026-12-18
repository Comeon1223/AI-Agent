from mcp.server.fastmcp import FastMCP

mcp = FastMCP()

@mcp.tool()
def add(a:int, b:int) -> int:
    return a+b

@mcp.tool()
def sub(a:int, b:int) -> int:
    return a-b

@mcp.tool()
def mul(a:int, b:int) -> int:
    return a*b

@mcp.tool()
def div(a:int, b:int) ->int:
    return a/b


if __name__ == "__main__":
    mcp.run("stdio")
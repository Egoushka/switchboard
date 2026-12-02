"""A stdio MCP server with two known tools, spawned by test_measure.py."""

from mcp.server.mcpserver import MCPServer

server = MCPServer("fake-stdio")


@server.tool(name="alpha_echo", description="Echo the text back.")
def alpha_echo(text: str) -> str:
    return text


@server.tool(name="alpha_count", description="Count the words in a text.")
def alpha_count(text: str, limit: int = 10) -> int:
    return len(text.split())


if __name__ == "__main__":
    server.run("stdio")

"""Source fixture for AgentPassport. The scanner reads it without importing it."""

from agents import Agent
from mcp.server.fastmcp import FastMCP

reader = Agent(name="Reader")
server = FastMCP("Docs")


@server.tool()
def read_document() -> str:
    return "A sample document."

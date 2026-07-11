import logging
import os
import sys
from typing import Any

from fastmcp import FastMCP

from .tools.openapi import register_openapi_tools


logging.basicConfig(level=logging.INFO)

mcp = FastMCP("MCP server for LiteLLM admin")

registered_tool_count = register_openapi_tools(mcp)
logging.info(f"Registered {registered_tool_count} LiteLLM OpenAPI tools")


def run_server(server: Any = mcp) -> None:
    """Run the MCP server over stdio or Streamable HTTP."""
    transport = os.getenv("MCP_TRANSPORT", "stdio").strip().lower()

    if transport == "stdio":
        server.run()
        return

    if transport == "http":
        host = os.getenv("MCP_HOST", "0.0.0.0")
        port = int(os.getenv("MCP_PORT", "8000"))
        server.run(transport="http", host=host, port=port)
        return

    raise ValueError("MCP_TRANSPORT must be either 'stdio' or 'http'")


def main():
    try:
        run_server()
    except Exception as e:
        logging.error(f"Failed to run MCP server: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

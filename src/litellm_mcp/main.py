import logging
import sys

from fastmcp import FastMCP

from .tools.openapi import register_openapi_tools


logging.basicConfig(level=logging.INFO)

mcp = FastMCP("MCP server for LiteLLM admin")

registered_tool_count = register_openapi_tools(mcp)
logging.info(f"Registered {registered_tool_count} LiteLLM OpenAPI tools")


def main():
    try:
        mcp.run()
    except Exception as e:
        logging.error(f"Failed to run MCP server: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

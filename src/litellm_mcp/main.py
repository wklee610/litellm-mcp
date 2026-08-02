import logging
import os
import sys

from fastmcp import FastMCP

from .tools.openapi import register_openapi_tools


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def create_server() -> FastMCP:
    server = FastMCP("MCP server for LiteLLM admin")
    registered_tool_count = register_openapi_tools(server)
    logger.info("Registered %s LiteLLM OpenAPI tools", registered_tool_count)
    return server


def run_server(server: FastMCP) -> None:
    """Run the MCP server over stdio or Streamable HTTP."""
    transport = os.getenv("MCP_TRANSPORT", "stdio").strip().lower()

    if transport == "stdio":
        server.run()
        return

    if transport == "http":
        host = os.getenv("MCP_HOST", "0.0.0.0")
        port = int(os.getenv("MCP_PORT", "8000"))
        path = os.getenv("MCP_PATH", "/mcp")
        stateless_http = parse_bool(os.getenv("MCP_STATELESS_HTTP", "false"))
        server.run(
            transport="http",
            host=host,
            port=port,
            path=path,
            json_response=False,
            stateless_http=stateless_http,
        )
        return

    raise ValueError("MCP_TRANSPORT must be either 'stdio' or 'http'")


def parse_bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean value: {value}")


def main():
    try:
        run_server(create_server())
    except KeyboardInterrupt:
        logger.info("MCP server stopped")
    except Exception as exc:
        logger.error("Failed to run MCP server: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

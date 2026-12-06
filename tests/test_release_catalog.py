import asyncio
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastmcp import Client

from litellm_mcp.main import create_server
from litellm_mcp.tools.openapi import build_operations


class ReleaseCatalogTests(unittest.TestCase):
    def test_websocket_documentation_is_distinct_from_an_http_get(self):
        paths = {
            "/ws": {"get": {"tags": ["WebSocket"], "responses": {"101": {}}}},
            "/status": {"get": {"tags": ["WebSocket"], "responses": {"200": {}}}},
        }
        self.assertEqual([op.path for op in build_operations({"paths": paths})], ["/status"])

    def test_file_mode_exposes_the_versioned_tool_catalog(self):
        snapshot = Path(__file__).resolve().parents[1] / "openapi" / "litellm-1.112.2.json"
        with patch.dict(os.environ, {
            "LITELLM_OPENAPI_VERSION": "1.112.2",
            "LITELLM_OPENAPI_SOURCE": "file",
            "LITELLM_OPENAPI_PATH": str(snapshot),
        }):
            server = create_server()

        async def list_tools():
            async with Client(server) as client:
                return await client.list_tools()

        tools = asyncio.run(list_tools())
        names = {tool.name for tool in tools}
        self.assertEqual(len(tools), 1099)
        self.assertEqual(len(names), len(tools))
        self.assertLessEqual(max(map(len, names)), 64)
        routes = {tool.description.splitlines()[0] for tool in tools if tool.description}
        self.assertIn("GET /v1/mcp/sessions", routes)
        self.assertIn("POST /v1/mcp/server/import", routes)
        self.assertNotIn("GET /v1/a2a/discover", routes)
        self.assertNotIn("POST /usage/ai/chat", routes)
        self.assertNotIn("GET /v1/live/sessions", routes)

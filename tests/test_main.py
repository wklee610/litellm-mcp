import os
import unittest
from unittest.mock import Mock, patch

from litellm_mcp.main import parse_bool, run_server


class ServerTransportTests(unittest.TestCase):
    def test_stdio_is_the_default(self):
        server = Mock()
        with patch.dict(os.environ, {}, clear=True):
            run_server(server)

        server.run.assert_called_once_with()

    def test_http_uses_streaming_responses_and_configured_path(self):
        server = Mock()
        environment = {
            "MCP_TRANSPORT": "http",
            "MCP_HOST": "127.0.0.1",
            "MCP_PORT": "9000",
            "MCP_PATH": "/litellm/mcp",
            "MCP_STATELESS_HTTP": "true",
        }
        with patch.dict(os.environ, environment, clear=True):
            run_server(server)

        server.run.assert_called_once_with(
            transport="http",
            host="127.0.0.1",
            port=9000,
            path="/litellm/mcp",
            json_response=False,
            stateless_http=True,
        )

    def test_boolean_parser_rejects_unknown_values(self):
        with self.assertRaisesRegex(ValueError, "Invalid boolean"):
            parse_bool("sometimes")


if __name__ == "__main__":
    unittest.main()

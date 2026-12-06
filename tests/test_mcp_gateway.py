import inspect
import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import httpx

from litellm_mcp.connections.litellm import LiteLLMClient
from litellm_mcp.tools.openapi import build_operations, make_openapi_tool


class MCPGatewayTests(unittest.TestCase):
    def test_gateway_posts_forward_one_json_message_and_both_accept_types(self):
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

        def gateway(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["accept"], "application/json, text/event-stream")
            self.assertEqual(request.headers["content-type"], "application/json")
            self.assertEqual(json.loads(request.content), message)
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {}})

        paths = {
            "/mcp": {},
            "/mcp/proxy": {},
            "/{mcp_server_name}/mcp": {"mcp_server_name": "test-server"},
            "/toolset/{toolset_name}/mcp": {"toolset_name": "test-toolset"},
        }
        with ExitStack() as stack:
            http = stack.enter_context(httpx.Client(
                base_url="http://litellm.test", transport=httpx.MockTransport(gateway)
            ))
            stack.enter_context(patch.dict(
                "os.environ", LITELLM_URL="http://litellm.test", LITELLM_MASTER_KEY="test-key"
            ))
            with patch("litellm_mcp.connections.litellm.httpx.Client", return_value=http):
                client = LiteLLMClient()
            stack.enter_context(patch("litellm_mcp.tools.openapi.get_litellm_client", return_value=client))
            for path, args in paths.items():
                with self.subTest(path=path):
                    params = [{"in": "path", "name": name, "required": True} for name in args]
                    op, = build_operations({"paths": {path: {"post": {"parameters": params}}}})
                    tool = make_openapi_tool(op)
                    body = inspect.signature(tool).parameters["request_body"]
                    self.assertIs(body.default, inspect.Parameter.empty)
                    self.assertEqual(tool(request_body=message, **args)["id"], 1)

    def test_rest_tool_call_has_its_own_body_and_headers(self):
        op, = build_operations({"paths": {"/mcp-rest/tools/call": {"post": {}}}})
        self.assertEqual(op.request_body_schema["required"], ["name"])
        self.assertIn("server_id", op.request_body_schema["properties"])
        body = {"name": "ping", "arguments": {}, "server_id": "local"}
        with patch("litellm_mcp.tools.openapi.get_litellm_client") as get_client:
            make_openapi_tool(op)(request_body=body)
            forwarded = get_client.return_value.request.call_args.kwargs
        self.assertEqual(forwarded["json_data"], body)
        self.assertEqual(forwarded["headers"], {})

    def test_uses_declared_body_and_preserves_bodyless_operations(self):
        declared = {"required": False, "content": {"text/plain": {"schema": {"type": "string"}}}}
        ops = build_operations({"paths": {
            "/mcp": {"get": {}, "post": {"requestBody": declared}},
            "/v1/mcp/server/{server_id}/pin": {"post": {}},
        }})
        operations = {(op.method, op.path): op for op in ops}
        post = operations["POST", "/mcp"]
        self.assertEqual(post.request_content_type, "text/plain")
        self.assertFalse(post.request_body_required)
        for op in (operations["GET", "/mcp"], operations["POST", "/v1/mcp/server/{server_id}/pin"]):
            self.assertNotIn("request_body", inspect.signature(make_openapi_tool(op)).parameters)

    def test_registration_accepts_optional_client_metadata(self):
        spec = {"paths": {"/{mcp_server_name}/register": {"post": {"parameters": [
            {"in": "path", "name": "mcp_server_name", "required": True},
        ]}}}}
        op, = build_operations(spec)
        tool = make_openapi_tool(op)
        self.assertIsNone(inspect.signature(tool).parameters["request_body"].default)
        metadata = {"client_name": "example", "redirect_uris": ["https://client.test/cb"]}
        with patch("litellm_mcp.tools.openapi.get_litellm_client") as get_client:
            tool(mcp_server_name="demo", request_body=metadata)
            request = get_client.return_value.request.call_args
        self.assertEqual(request.args, ("POST", "/demo/register"))
        self.assertEqual(request.kwargs["json_data"], metadata)

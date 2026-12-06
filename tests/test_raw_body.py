import unittest
from unittest.mock import patch

import httpx

from litellm_mcp.connections.litellm import LiteLLMClient
from litellm_mcp.tools.openapi import build_operations, make_openapi_tool


class RawRequestBodyTests(unittest.TestCase):
    def setUp(self):
        self.requests = []

        def respond(request):
            self.requests.append(request)
            return httpx.Response(200, json={"ok": True})

        http_client = httpx.Client(
            base_url="http://proxy.test",
            transport=httpx.MockTransport(respond),
        )
        self.addCleanup(http_client.close)
        with patch.dict("os.environ", {
            "LITELLM_URL": "http://proxy.test",
            "LITELLM_MASTER_KEY": "test",
        }), patch("litellm_mcp.connections.litellm.httpx.Client", return_value=http_client):
            client = LiteLLMClient()
        client_patch = patch("litellm_mcp.tools.openapi.get_litellm_client", return_value=client)
        client_patch.start()
        self.addCleanup(client_patch.stop)

    @staticmethod
    def make_tool(path, media_type, schema):
        operation = {"requestBody": {"required": True, "content": {media_type: {"schema": schema}}}}
        spec = {"paths": {path: {"post": operation}}}
        return make_openapi_tool(build_operations(spec)[0])

    def test_binary_payloads_are_decoded_before_sending(self):
        tool = self.make_tool("/cursor-cli/example", "application/connect+proto",
                              {"type": "string", "format": "binary"})
        self.assertIn("base64", tool.__doc__)
        self.assertEqual(tool(request_body="AP8="), {"ok": True})
        request = self.requests[0]
        self.assertEqual(request.content, b"\x00\xff")
        self.assertEqual(request.headers["content-type"], "application/connect+proto")

        tool(request_body="AP8=", request_headers={"content-type": "application/proto"})
        self.assertEqual(self.requests[1].headers.get_list("Content-Type"), ["application/proto"])

        self.assertIn("error", tool(request_body="bad!"))
        self.assertEqual(len(self.requests), 2)

    def test_sdp_offer_is_sent_as_raw_text(self):
        tool = self.make_tool("/v1/realtime/translations/calls", "application/sdp", {"type": "string"})
        offer = "v=0\r\ns=mcp test\r\n"
        self.assertEqual(tool(request_body=offer), {"ok": True})
        self.assertEqual(self.requests[0].content, offer.encode())
        self.assertEqual(self.requests[0].headers["content-type"], "application/sdp")

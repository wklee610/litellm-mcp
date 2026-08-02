import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastmcp import FastMCP

from litellm_mcp.configs.config import OpenAPIConfig
from litellm_mcp.tools.openapi import (
    MAX_TOOL_NAME_LENGTH,
    build_multipart_files,
    build_operations,
    call_openapi_operation,
    load_openapi_spec,
    make_openapi_tool,
)


def make_spec():
    return {
        "openapi": "3.1.0",
        "info": {"title": "LiteLLM API", "version": "1.94.0"},
        "components": {
            "schemas": {
                "UploadBody": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "optional_file": {
                            "anyOf": [
                                {
                                    "type": "string",
                                    "contentMediaType": "application/octet-stream",
                                },
                                {"type": "null"},
                            ]
                        },
                        "purpose": {"type": "string"},
                    },
                }
            }
        },
        "paths": {
            "/health": {
                "get": {"operationId": "health"},
                "head": {"operationId": "health_head"},
                "trace": {"operationId": "health_trace"},
            },
            "/files": {
                "post": {
                    "operationId": "create_file",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "multipart/form-data": {
                                "schema": {"$ref": "#/components/schemas/UploadBody"}
                            }
                        },
                    },
                }
            },
        },
    }


class OpenAPILoaderTests(unittest.TestCase):
    def test_loads_a_version_pinned_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "openapi.json"
            path.write_text(json.dumps(make_spec()), encoding="utf-8")
            config = OpenAPIConfig(
                source="file",
                path=str(path),
                expected_version="1.94.0",
            )

            loaded = load_openapi_spec(config)

        self.assertEqual(loaded["info"]["version"], "1.94.0")

    def test_auto_falls_back_to_file_when_remote_is_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "openapi.json"
            path.write_text(json.dumps(make_spec()), encoding="utf-8")
            config = OpenAPIConfig(source="auto", path=str(path))
            client = Mock()
            client.get.return_value = {
                "error": "LiteLLM returned an error",
                "status_code": 404,
            }

            with patch(
                "litellm_mcp.tools.openapi.get_litellm_client",
                return_value=client,
            ):
                loaded = load_openapi_spec(config)

        self.assertEqual(loaded["info"]["version"], "1.94.0")

    def test_rejects_a_mismatched_file_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "openapi.json"
            path.write_text(json.dumps(make_spec()), encoding="utf-8")
            config = OpenAPIConfig(
                source="file",
                path=str(path),
                expected_version="1.93.0",
            )

            with self.assertRaisesRegex(RuntimeError, "version mismatch"):
                load_openapi_spec(config)


class OperationTests(unittest.TestCase):
    def test_registers_head_trace_and_multipart_operations(self):
        operations = build_operations(make_spec())

        self.assertEqual(len(operations), 4)
        self.assertEqual(
            {operation.method for operation in operations},
            {"GET", "HEAD", "TRACE", "POST"},
        )
        upload = next(operation for operation in operations if operation.path == "/files")
        self.assertEqual(upload.multipart_file_fields, ("file", "optional_file"))
        self.assertIn("content_base64", make_openapi_tool(upload).__doc__)

    def test_all_generated_tools_register_with_fastmcp(self):
        server = FastMCP("test")
        operations = build_operations(make_spec())
        for operation in operations:
            server.tool()(make_openapi_tool(operation))

        tools = asyncio.run(server.list_tools())

        self.assertEqual(len(tools), len(operations))

    def test_long_tool_names_are_unique_and_within_the_limit(self):
        prefix = "long_operation_name_" * 5
        spec = {
            "paths": {
                "/one": {"get": {"operationId": f"{prefix}one"}},
                "/two": {"get": {"operationId": f"{prefix}two"}},
            }
        }

        names = [operation.tool_name for operation in build_operations(spec)]

        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(len(name) <= MAX_TOOL_NAME_LENGTH for name in names))


class MultipartTests(unittest.TestCase):
    def test_builds_files_and_regular_form_fields(self):
        fields = build_multipart_files(
            {
                "file": {
                    "filename": "test.prompt",
                    "content_base64": base64.b64encode(b"Hello").decode("ascii"),
                    "content_type": "text/plain",
                },
                "purpose": "assistants",
                "tags": ["one", "two"],
            },
            ("file",),
        )

        self.assertEqual(
            fields,
            [
                ("file", ("test.prompt", b"Hello", "text/plain")),
                ("purpose", (None, "assistants")),
                ("tags", (None, "one")),
                ("tags", (None, "two")),
            ],
        )

    def test_rejects_plain_text_for_a_binary_file_field(self):
        with self.assertRaisesRegex(ValueError, "content_base64"):
            build_multipart_files({"file": "not encoded"}, ("file",))

    def test_operation_forwards_multipart_without_manual_content_type(self):
        operation = next(
            operation
            for operation in build_operations(make_spec())
            if operation.path == "/files"
        )
        client = Mock()
        client.request.return_value = {"ok": True}
        request_body = {
            "file": {
                "filename": "test.txt",
                "content_base64": base64.b64encode(b"content").decode("ascii"),
            },
            "purpose": "assistants",
        }

        with patch(
            "litellm_mcp.tools.openapi.get_litellm_client",
            return_value=client,
        ):
            result = call_openapi_operation(
                operation,
                {"request_body": request_body},
            )

        self.assertEqual(result, {"ok": True})
        request = client.request.call_args.kwargs
        self.assertIsNone(request["data"])
        self.assertNotIn("Content-Type", request["headers"])
        self.assertEqual(request["files"][0][0], "file")


if __name__ == "__main__":
    unittest.main()

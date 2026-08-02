import os
import unittest
from unittest.mock import patch

from litellm_mcp.configs.config import get_openapi_config


class OpenAPIConfigTests(unittest.TestCase):
    def test_defaults_to_auto_remote_source(self):
        with patch.dict(os.environ, {}, clear=True):
            config = get_openapi_config()

        self.assertEqual(config.source, "auto")
        self.assertEqual(config.url, "/openapi.json")
        self.assertIsNone(config.path)

    def test_file_source_requires_a_path(self):
        with patch.dict(
            os.environ,
            {"LITELLM_OPENAPI_SOURCE": "file"},
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "LITELLM_OPENAPI_PATH"):
                get_openapi_config()

    def test_reads_version_pinned_file_configuration(self):
        environment = {
            "LITELLM_OPENAPI_SOURCE": "file",
            "LITELLM_OPENAPI_PATH": "/specs/litellm-1.94.0.json",
            "LITELLM_OPENAPI_VERSION": "1.94.0",
        }
        with patch.dict(os.environ, environment, clear=True):
            config = get_openapi_config()

        self.assertEqual(config.source, "file")
        self.assertEqual(config.path, environment["LITELLM_OPENAPI_PATH"])
        self.assertEqual(config.expected_version, "1.94.0")


if __name__ == "__main__":
    unittest.main()

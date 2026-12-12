import os
import sys
import unittest
from unittest.mock import patch

import clipper


class LlmProviderTests(unittest.TestCase):
    def setUp(self):
        clipper._CLIENT = None

    def tearDown(self):
        clipper._CLIENT = None

    @patch("openai.OpenAI")
    def test_ollama_uses_local_url_without_prompting_for_api_key(self, openai_client):
        with patch.object(clipper.getpass, "getpass", side_effect=AssertionError):
            client = clipper.make_client("ollama", "http://localhost:11434/v1/")

        self.assertIs(client, openai_client.return_value)
        self.assertEqual(openai_client.call_args.kwargs["api_key"], "ollama")
        self.assertEqual(
            openai_client.call_args.kwargs["base_url"],
            "http://localhost:11434/v1",
        )

    @patch("openai.OpenAI")
    def test_deepseek_keeps_existing_api_configuration(self, openai_client):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-key"}):
            clipper.make_client("deepseek", "http://unused")

        self.assertEqual(openai_client.call_args.kwargs["api_key"], "test-key")
        self.assertEqual(
            openai_client.call_args.kwargs["base_url"],
            "https://api.deepseek.com",
        )

    def test_ollama_uses_local_model_default(self):
        argv = ["clipper.py", "--preview-heading", "TEST", "--provider", "ollama"]
        with patch.object(sys, "argv", argv), patch.object(clipper, "preview_heading") as preview:
            clipper.main()

        self.assertEqual(preview.call_args.args[0].model, "qwen3:8b")

    def test_deepseek_keeps_existing_model_default(self):
        argv = ["clipper.py", "--preview-heading", "TEST"]
        with patch.object(sys, "argv", argv), patch.object(clipper, "preview_heading") as preview:
            clipper.main()

        self.assertEqual(preview.call_args.args[0].model, "deepseek-chat")


if __name__ == "__main__":
    unittest.main()

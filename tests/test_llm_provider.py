import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
        self.assertEqual(
            openai_client.call_args.kwargs["timeout"],
            clipper.OLLAMA_TIMEOUT_SECONDS,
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
        self.assertEqual(openai_client.call_args.kwargs["timeout"], 120)

    def test_ollama_logs_failures_without_logging_prompt_content(self):
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=""))]
        )
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=Mock(return_value=response))
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "ollama.log"
            with patch.object(clipper, "OLLAMA_LOG_PATH", log_path), \
                    patch.object(clipper.time, "sleep"):
                with self.assertRaises(RuntimeError):
                    clipper.ask_llm(
                        client,
                        "qwen3:8b",
                        "system prompt",
                        "private transcript text",
                        provider="ollama",
                    )

            log_contents = log_path.read_text(encoding="utf-8")

        self.assertIn("model='qwen3:8b'", log_contents)
        self.assertIn("JSONDecodeError", log_contents)
        self.assertIn("attempt=4/4", log_contents)
        self.assertNotIn("private transcript text", log_contents)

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

    def test_main_loads_project_dotenv_before_parsing_arguments(self):
        argv = ["clipper.py", "--preview-heading", "TEST"]
        parse_args = clipper.parse_args
        events = []

        def parse_after_loading_dotenv():
            events.append("parse_args")
            return parse_args()

        def load_project_dotenv(*_args, **_kwargs):
            events.append(".env")

        with patch("dotenv.load_dotenv", side_effect=load_project_dotenv) as load_dotenv, \
                patch.object(sys, "argv", argv), \
                patch.object(clipper, "preview_heading"), \
                patch.object(clipper, "parse_args", side_effect=parse_after_loading_dotenv):
            clipper.main()

        load_dotenv.assert_called_once_with(
            Path(clipper.__file__).resolve().parent / ".env",
            override=False,
        )
        self.assertEqual(events, [".env", "parse_args"])

    def test_need_ffmpeg_installs_with_winget_when_tools_are_missing(self):
        available = {"winget"}

        def find_tool(name):
            return f"C:\\tools\\{name}.exe" if name in available else None

        def install(*_args, **_kwargs):
            available.update({"ffmpeg", "ffprobe"})
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with patch.object(clipper.shutil, "which", side_effect=find_tool), \
                patch.object(clipper.os, "name", "nt"), \
                patch.object(clipper.subprocess, "run", side_effect=install) as run, \
                patch.object(clipper, "refresh_windows_path"):
            clipper.need_ffmpeg()

        self.assertIn("Gyan.FFmpeg", run.call_args.args[0])

    @patch("clipper.ffmpeg", return_value=(True, ""))
    def test_nvenc_probe_uses_supported_frame_dimensions(self, ffmpeg):
        self.assertTrue(clipper.check_nvenc()[0])
        self.assertIn("color=c=black:s=256x256:d=0.1", ffmpeg.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
    
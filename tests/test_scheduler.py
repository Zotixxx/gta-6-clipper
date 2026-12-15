import base64
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from uploader import scheduler
from uploader_runner import main as uploader_main


class SchedulerTests(unittest.TestCase):
    @patch("uploader.scheduler.subprocess.run")
    def test_create_uses_runner_and_resolved_windows_account(self, run):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout="DOMAIN\\clipuser\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ]

        enabled, error = scheduler.enable_scheduler("Uploader", interval_hours=1)

        self.assertTrue(enabled)
        self.assertEqual(error, "")
        self.assertEqual(run.call_args_list[0].args[0], ["whoami"])
        create_command = run.call_args_list[1].args[0]
        self.assertEqual(create_command[0:2], ["schtasks", "/create"])
        create_args = create_command
        self.assertEqual(create_args[create_args.index("/ru") + 1], "DOMAIN\\clipuser")
        self.assertEqual(create_args[create_args.index("/rl") + 1], "LIMITED")
        task_action = create_args[create_args.index("/tr") + 1]
        self.assertEqual(task_action, scheduler._task_command())
        self.assertIn("uploader_runner.py", task_action)
        self.assertNotIn("cmd /c", task_action)
        settings_command = run.call_args_list[2].args[0]
        self.assertEqual(settings_command[:3], [
            "powershell.exe", "-NoProfile", "-NonInteractive",
        ])
        encoded_script = settings_command[settings_command.index("-EncodedCommand") + 1]
        decoded_script = base64.b64decode(encoded_script).decode("utf-16le")
        self.assertIn("DisallowStartIfOnBatteries = $false", decoded_script)
        self.assertIn("StopIfGoingOnBatteries = $false", decoded_script)
        self.assertIn("StartWhenAvailable = $true", decoded_script)

    @patch("uploader.scheduler.subprocess.run")
    def test_replacing_existing_task_failure_is_reported(self, run):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout="DOMAIN\\clipuser\n", stderr=""),
            SimpleNamespace(returncode=1, stdout="", stderr="update failed"),
        ]

        enabled, error = scheduler.enable_scheduler("Uploader", interval_hours=1)

        self.assertFalse(enabled)
        self.assertEqual(error, "update failed")
        self.assertEqual(run.call_args_list[1].args[0][0:2], ["schtasks", "/create"])

    @patch("uploader.scheduler.subprocess.run")
    def test_battery_settings_failure_is_reported(self, run):
        run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="settings failed")

        configured, error = scheduler._allow_battery_runs("Uploader")

        self.assertFalse(configured)
        self.assertEqual(error, "settings failed")

    def test_runner_imports_uploader_as_package(self):
        self.assertTrue(callable(uploader_main))


if __name__ == "__main__":
    unittest.main()

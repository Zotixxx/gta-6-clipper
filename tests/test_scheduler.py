import unittest
from types import SimpleNamespace
from unittest.mock import patch

from uploader import scheduler


class SchedulerTests(unittest.TestCase):
    @patch("uploader.scheduler.task_exists", return_value=False)
    @patch("uploader.scheduler.subprocess.run")
    def test_create_uses_resolved_windows_account(self, run, _task_exists):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout="DOMAIN\\clipuser\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ]

        enabled, error = scheduler.enable_scheduler("Uploader", interval_hours=1)

        self.assertTrue(enabled)
        self.assertEqual(error, "")
        self.assertEqual(run.call_args_list[0].args[0], ["whoami"])
        create_args = run.call_args_list[1].args[0]
        self.assertEqual(create_args[create_args.index("/ru") + 1], "DOMAIN\\clipuser")
        self.assertEqual(create_args[create_args.index("/rl") + 1], "LIMITED")

    @patch("uploader.scheduler.task_exists", return_value=True)
    @patch("uploader.scheduler.subprocess.run")
    def test_update_failure_is_reported(self, run, _task_exists):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout="DOMAIN\\clipuser\n", stderr=""),
            SimpleNamespace(returncode=1, stdout="", stderr="update failed"),
        ]

        enabled, error = scheduler.enable_scheduler("Uploader", interval_hours=1)

        self.assertFalse(enabled)
        self.assertEqual(error, "update failed")
        change_args = run.call_args_list[1].args[0]
        self.assertEqual(change_args[change_args.index("/ru") + 1], "DOMAIN\\clipuser")
        self.assertEqual(change_args[change_args.index("/rl") + 1], "LIMITED")


if __name__ == "__main__":
    unittest.main()

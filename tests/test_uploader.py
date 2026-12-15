import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from uploader.upload import caption_from_filename, InstagramUploader, FileLock  # noqa: E402


class CaptionTests(unittest.TestCase):
    def test_strips_leading_number_and_timestamp(self):
        self.assertEqual(
            caption_from_filename(Path("001_0h02m31s_s7_cool_moment.mp4")),
            "cool moment",
        )
        self.assertEqual(
            caption_from_filename(Path("02_12:34:56_my-clip_title.mov")),
            "my clip title",
        )
        self.assertEqual(caption_from_filename(Path("plain_name.mkv")), "plain name")


class FileLockTests(unittest.TestCase):
    def test_acquire_and_release(self):
        lock_path = Path(__file__).with_suffix(".testlock")
        lock_path.unlink(missing_ok=True)
        try:
            first = FileLock(lock_path)
            self.assertTrue(first.acquire(blocking=False))
            second = FileLock(lock_path)
            self.assertFalse(second.acquire(blocking=False))
            first.release()
            third = FileLock(lock_path)
            self.assertTrue(third.acquire(blocking=False))
            third.release()
        finally:
            lock_path.unlink(missing_ok=True)


class UploaderInitTests(unittest.TestCase):
    def test_creates_directories(self):
        tmp = Path(__file__).with_name("tmp_uploader_state")
        if tmp.exists():
            import shutil
            shutil.rmtree(tmp)
        try:
            config = {
                "instagram": {"session_profile": str(tmp / "profile")},
                "upload": {
                    "pending_folder": str(tmp / "pending"),
                    "uploaded_folder": str(tmp / "uploaded"),
                    "failed_folder": str(tmp / "failed"),
                    "state_file": str(tmp / "state.json"),
                    "lock_file": str(tmp / "upload.lock"),
                    "max_per_run": 3,
                },
            }
            up = InstagramUploader(config)
            self.assertTrue((tmp / "pending").is_dir())
            self.assertTrue((tmp / "uploaded").is_dir())
            self.assertTrue((tmp / "failed").is_dir())
            self.assertTrue((tmp / "profile").is_dir())
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class InstagramLoginTests(unittest.TestCase):
    class FakePage:
        def __init__(self, logged_in_after_prompt):
            self.url = "about:blank"
            self.logged_in_after_prompt = logged_in_after_prompt
            self.goto_calls = 0

        def goto(self, url, wait_until=None):
            self.goto_calls += 1
            if self.goto_calls == 1:
                self.url = "https://www.instagram.com/accounts/login/"
            else:
                self.url = (
                    "https://www.instagram.com/"
                    if self.logged_in_after_prompt
                    else "https://www.instagram.com/accounts/login/"
                )

        def locator(self, _selector):
            page = self

            class UsernameInput:
                def count(self):
                    return int("/accounts/login" in page.url)

            return UsernameInput()

    def test_first_login_waits_for_manual_confirmation_and_checks_session(self):
        uploader = object.__new__(InstagramUploader)
        page = self.FakePage(logged_in_after_prompt=True)

        with patch("builtins.input", return_value="") as prompt:
            uploader.prepare_login(page)

        prompt.assert_called_once_with("Press Enter after login is complete: ")
        self.assertEqual(page.goto_calls, 2)

    def test_already_logged_in_skips_manual_confirmation(self):
        uploader = object.__new__(InstagramUploader)
        page = self.FakePage(logged_in_after_prompt=True)
        page.url = "https://www.instagram.com/"
        page.goto_calls = 1

        with patch("builtins.input", side_effect=AssertionError):
            uploader.prepare_login(page)

        self.assertEqual(page.goto_calls, 2)


class RunEmptyTests(unittest.TestCase):
    def test_run_with_no_pending_returns_zero_without_browser(self):
        tmp = Path(__file__).with_name("tmp_empty_run")
        if tmp.exists():
            import shutil
            shutil.rmtree(tmp)
        try:
            (tmp / "pending").mkdir(parents=True)
            config = {
                "instagram": {"session_profile": str(tmp / "profile")},
                "upload": {
                    "pending_folder": str(tmp / "pending"),
                    "uploaded_folder": str(tmp / "uploaded"),
                    "failed_folder": str(tmp / "failed"),
                    "state_file": str(tmp / "state.json"),
                    "lock_file": str(tmp / "upload.lock"),
                },
            }
            up = InstagramUploader(config)
            with patch("uploader.upload.sync_playwright") as mock_playwright:
                count = up.run()
                self.assertEqual(count, 0)
                mock_playwright.assert_not_called()
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

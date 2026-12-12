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

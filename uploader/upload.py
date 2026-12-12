"""Instagram uploader: polls the pending folder and uploads videos via Chromium.

Designed to be run by the Windows Task Scheduler every hour. Safe to run
concurrently - a lock file prevents overlapping runs.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

if os.name == "nt":
    import msvcrt  # type: ignore[import-not-found]
else:
    import fcntl  # type: ignore[import-not-found]

from .state import UploadState

ROOT = Path(__file__).resolve().parent.parent


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class FileLock:
    """Cross-process lock file so two hourly runs never overlap."""
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh: Optional[int] = None

    def acquire(self, blocking: bool = True) -> bool:
        self._fh = os.open(str(self.path), os.O_CREAT | os.O_RDWR)
        try:
            if os.name == "nt":
                import msvcrt
                flags = msvcrt.LK_NBLCK if not blocking else msvcrt.LK_LOCK
                msvcrt.locking(self._fh, flags, 1)
            else:
                import fcntl
                flags = fcntl.LOCK_NB if not blocking else fcntl.LOCK_EX
                fcntl.flock(self._fh, flags)
        except (OSError, BlockingIOError):
            os.close(self._fh)
            self._fh = None
            return False
        return True

    def release(self) -> None:
        if self._fh is not None:
            try:
                os.close(self._fh)
            except OSError:
                pass
            self._fh = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


class InstagramUploader:
    """Plug your existing Chromium upload logic into upload_via_chromium()."""

    def __init__(self, config: dict) -> None:
        self.cfg = config
        up = config["upload"]
        self.pending = ROOT / up["pending_folder"]
        self.uploaded = ROOT / up["uploaded_folder"]
        self.failed = ROOT / up["failed_folder"]
        self.state_file = ROOT / up["state_file"]
        self.lock_file = ROOT / up["lock_file"]
        self.max_per_run = int(up.get("max_per_run", 5))
        for d in (self.pending, self.uploaded, self.failed):
            d.mkdir(parents=True, exist_ok=True)
        self.state = UploadState(self.state_file)

    # ------------------------------------------------------------------ upload
    def upload_via_chromium(self, video: Path) -> Optional[str]:
        """Launch Chromium, log in (persistent profile), post the Reel.

        Returns the Instagram shortcode on success, or None on failure.

        TODO: Replace this stub with your existing D:\\insta-upload logic.
        A reliable, portable approach on Windows:
          * Launch Chromium with --headless=new --no-sandbox --disable-gpu
            --user-data-dir=<profile> so cookies persist between runs.
          * Use selenium / playwright to open instagram.com, create a Reel,
            write caption, and publish.
          * Return the reel shortcode from the post URL.
        """
        raise NotImplementedError(
            "Implement upload_via_chromium() with your Chromium automation "
            "(selenium/playwright). See the TODO comment in uploader/upload.py."
        )

    # ------------------------------------------------------------------ run
    def run(self) -> int:
        """Process pending videos. Returns number uploaded this run."""
        with FileLock(self.lock_file) as lock:
            if not lock:
                log("Another upload run is already in progress; exiting.")
                return 0

            videos = sorted(
                p for p in self.pending.iterdir()
                if p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}
            )
            if not videos:
                log("No pending videos.")
                return 0

            log(f"Found {len(videos)} pending video(s) (max {self.max_per_run} this run).")
            uploaded_count = 0
            for video in videos[: self.max_per_run]:
                if self.state.is_uploaded(video):
                    log(f"Skipping already-uploaded: {video.name}")
                    continue

                log(f"Uploading: {video.name}")
                try:
                    shortcode = self.upload_via_chromium(video)
                except NotImplementedError:
                    log("upload_via_chromium() not implemented yet - video left in pending.")
                    break
                except Exception as exc:  # noqa: BLE001
                    log(f"Upload failed for {video.name}: {exc}")
                    self.state.mark_failed(video, str(exc))
                    shutil.move(str(video), str(self.failed / video.name))
                    continue

                if shortcode:
                    self.state.mark_uploaded(video, shortcode)
                    shutil.move(str(video), str(self.uploaded / video.name))
                    log(f"Uploaded -> {self.uploaded / video.name} (shortcode: {shortcode})")
                    uploaded_count += 1
                else:
                    log(f"Upload returned no shortcode for {video.name}")
                    self.state.mark_failed(video, "no shortcode returned")
                    shutil.move(str(video), str(self.failed / video.name))

            log(f"Run complete: {uploaded_count} uploaded.")
            return uploaded_count


def main() -> int:
    config_path = ROOT / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    return InstagramUploader(config).run()


if __name__ == "__main__":
    sys.exit(main())

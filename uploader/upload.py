r"""Instagram uploader: polls the pending folder and uploads videos via Chromium.

Designed to be run by the Windows Task Scheduler every hour. Safe to run
concurrently - a lock file prevents overlapping runs.

The Chromium automation is adapted from D:\insta-upload\instagram_uploader.py
and uses a visible browser with a persistent profile, so cookies / login
state survive between runs. On the very first run you must log in manually
in the opened browser and press Enter; later runs resume the session.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

if os.name == "nt":
    import msvcrt  # type: ignore[import-not-found]
else:
    import fcntl  # type: ignore[import-not-found]

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .state import UploadState

ROOT = Path(__file__).resolve().parent.parent

SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".m4v"}
FILE_INPUT_TIMEOUT_MS = 120_000
CROP_SCREEN_TIMEOUT_MS = 120_000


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


def caption_from_filename(path: Path) -> str:
    """Derive an Instagram caption from a video filename."""
    title = re.sub(r"^\d+[_\s.-]+", "", path.stem)
    title, timestamp_removed = re.subn(
        r"^(?:(?:\d+h)?\d+m\d+(?:\.\d+)?s|\d{1,2}:\d{2}(?::\d{2})?)[_\s.-]+",
        "",
        title,
        flags=re.IGNORECASE,
    )
    if timestamp_removed:
        title = re.sub(r"^s\d+[_\s.-]+", "", title, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", title.replace("_", " ").replace("-", " ")).strip()


class InstagramUploader:
    """Upload pending videos to Instagram as Reels via a visible Chromium."""

    def __init__(self, config: dict) -> None:
        self.cfg = config
        up = config["upload"]
        self.pending = ROOT / up["pending_folder"]
        self.uploaded = ROOT / up["uploaded_folder"]
        self.failed = ROOT / up["failed_folder"]
        self.state_file = ROOT / up["state_file"]
        self.lock_file = ROOT / up["lock_file"]
        self.max_per_run = int(up.get("max_per_run", 5))
        prof = config.get("instagram", {}).get("session_profile", "uploader/chromium_profile")
        self.profile_dir = ROOT / prof
        for d in (self.pending, self.uploaded, self.failed):
            d.mkdir(parents=True, exist_ok=True)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.state = UploadState(self.state_file)

    # ------------------------------------------------------------------ helpers
    def click_text(self, page, label: str, timeout: int = 10_000) -> None:
        if label == "Create":
            new_post_link = page.locator('a:has(svg[aria-label="New post"])').filter(
                visible=True
            )
            try:
                new_post_link.first.click(timeout=timeout)
                return
            except PlaywrightTimeoutError:
                pass

        candidates = (
            page.get_by_text(label, exact=True),
            page.get_by_role("button", name=label, exact=True),
            page.get_by_role("menuitem", name=label, exact=True),
            page.get_by_role("link", name=label, exact=True),
        )
        last_error = None
        for candidate in candidates:
            try:
                candidate.filter(visible=True).first.click(timeout=timeout)
                return
            except PlaywrightTimeoutError as error:
                last_error = error
        raise RuntimeError(
            f"Could not find a clickable Instagram control labelled {label!r}."
        ) from last_error

    def is_login_page(self, page) -> bool:
        return "/accounts/login" in page.url or page.locator(
            'input[name="username"]'
        ).count() > 0

    def prepare_login(self, page) -> None:
        page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
        if self.is_login_page(page):
            print(
                "Log in to Instagram in the opened browser, complete any prompts, "
                "then return here."
            )
            input("Press Enter after login is complete: ")
            page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
            if self.is_login_page(page):
                raise RuntimeError(
                    "Instagram still appears to be logged out. Log in and run again."
                )

    def find_caption_field(self, page):
        selectors = (
            'textarea[aria-label*="caption" i]',
            'textarea[placeholder*="caption" i]',
            '[contenteditable="true"][aria-label*="caption" i]',
            '[contenteditable="true"][role="textbox"]',
            '[contenteditable="true"][data-lexical-editor="true"]',
        )
        for selector in selectors:
            field = page.locator(selector).last
            if field.count() and field.is_visible():
                return field
        return None

    def wait_for_caption_field(self, page):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            field = self.find_caption_field(page)
            if field is not None:
                return field
            next_button = page.get_by_role("button", name="Next", exact=True).last
            if next_button.count() and next_button.is_visible():
                next_button.click()
                page.wait_for_timeout(700)
                continue
            page.wait_for_timeout(300)
        raise RuntimeError(
            "Instagram did not show a caption field after selecting the Reel. "
            "The upload flow may have changed; no upload was marked complete."
        )

    def select_reel_crop_ratio(self, page) -> None:
        crop_dialog = page.get_by_role("dialog", name="Crop")
        try:
            crop_dialog.wait_for(state="visible", timeout=CROP_SCREEN_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "Instagram did not show the Reel crop screen after selecting the video."
            ) from error

        crop_menu_button = crop_dialog.locator(
            'button:has(svg[aria-label="Select crop"])'
        )
        try:
            crop_menu_button.click(timeout=10_000)
        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "Could not open Instagram's crop-ratio menu using the Select crop "
                "button."
            ) from error

        ratio_option = crop_dialog.get_by_text("9:16", exact=True).filter(visible=True)
        try:
            ratio_option.first.click(timeout=10_000)
        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "Instagram's crop-ratio menu opened, but its 9:16 option was not found."
            ) from error

    def wait_for_upload_completion(self, page, video_path: Path) -> None:
        success_messages = (
            "Your reel has been shared",
            "Your post has been shared",
            "Reel shared",
        )
        last_notice = time.monotonic()
        while True:
            for message in success_messages:
                if page.get_by_text(re.compile(re.escape(message), re.I)).count():
                    return
            if time.monotonic() - last_notice >= 60:
                print(
                    f"Still waiting for Instagram to finish uploading {video_path.name!r}; "
                    "the browser will remain open."
                )
                last_notice = time.monotonic()
            page.wait_for_timeout(1000)

    def dismiss_share_confirmation(self, page) -> None:
        self.click_text(page, "Done")
        confirmation = page.get_by_text(
            re.compile(r"Your (?:reel|post) has been shared|Reel shared", re.I)
        ).filter(visible=True)
        try:
            confirmation.first.wait_for(state="hidden", timeout=15_000)
        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "Instagram confirmed the upload, but its share confirmation did not "
                "close. The upload is saved in history; rerun to continue with the "
                "remaining videos."
            ) from error

    def extract_shortcode(self, page) -> Optional[str]:
        """Best-effort: read the reel shortcode from the current URL."""
        match = re.search(r"/reel/([A-Za-z0-9_-]+)/", page.url)
        if match:
            return match.group(1)
        return None

    # ------------------------------------------------------------------ per video
    def upload_one_reel(self, page, video: Path) -> Optional[str]:
        """Upload a single video as a Reel using an already-open page.

        Returns the Instagram shortcode on success, or None on failure.
        """
        self.click_text(page, "Create")
        self.click_text(page, "Post")

        file_input = page.locator('input[type="file"]').last
        try:
            file_input.wait_for(state="attached", timeout=15_000)
        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "Instagram did not open the Reel file picker."
            ) from error
        file_input.set_input_files(str(video), timeout=FILE_INPUT_TIMEOUT_MS)

        self.select_reel_crop_ratio(page)
        caption_field = self.wait_for_caption_field(page)
        caption_field.fill(caption_from_filename(video))
        self.click_text(page, "Share")
        self.wait_for_upload_completion(page, video)
        shortcode = self.extract_shortcode(page)
        self.dismiss_share_confirmation(page)
        return shortcode

    # ------------------------------------------------------------------ public entry
    def upload_via_chromium(self, video: Path) -> Optional[str]:
        """Launch a visible Chromium session (persistent profile), log in once if
        needed, upload the video as a Reel, then close the browser.

        Returns the Instagram shortcode on success, or None on failure.
        """
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(self.profile_dir),
                headless=False,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                self.prepare_login(page)
                return self.upload_one_reel(page, video)
            finally:
                context.close()

    # ------------------------------------------------------------------ run
    def run(self) -> int:
        """Process pending videos. Returns number uploaded this run.

        A single visible Chromium session is launched for the whole run and
        reused for every pending video, matching the insta-upload batch flow.
        """
        with FileLock(self.lock_file) as lock:
            if not lock:
                log("Another upload run is already in progress; exiting.")
                return 0

            videos = sorted(
                p for p in self.pending.iterdir()
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
            )
            if not videos:
                log("No pending videos.")
                return 0

            log(f"Found {len(videos)} pending video(s) (max {self.max_per_run} this run).")
            uploaded_count = 0

            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(self.profile_dir),
                    headless=False,
                )
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    self.prepare_login(page)

                    for video in videos[: self.max_per_run]:
                        if self.state.is_uploaded(video):
                            log(f"Skipping already-uploaded: {video.name}")
                            continue

                        log(f"Uploading: {video.name}")
                        try:
                            shortcode = self.upload_one_reel(page, video)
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

                finally:
                    context.close()

            log(f"Run complete: {uploaded_count} uploaded.")
            return uploaded_count


def main() -> int:
    config_path = ROOT / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    return InstagramUploader(config).run()


if __name__ == "__main__":
    sys.exit(main())

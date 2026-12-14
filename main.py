#!/usr/bin/env python3
"""Entry point: run the clipper, then enable the hourly Instagram uploader.

All paths are relative to this file's directory so the project is portable.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_config() -> dict:
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def run_clipper(args: list[str]) -> int:
    """Invoke clipper.py with the user's arguments. Returns its exit code."""
    clipper = ROOT / "clipper.py"
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = None
    cmd = ([str(python), str(clipper)] if python else ["python", str(clipper)]) + args
    print(f"[clipper] Running: {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def queue_clips_to_pending(config: dict) -> list[Path]:
    """Queue generated clips once, retaining output files as a render cache."""
    clip_cfg = config.get("clipper", {})
    output_root = ROOT / clip_cfg.get("output_root", "output")
    pending = ROOT / config["upload"]["pending_folder"]
    pending.mkdir(parents=True, exist_ok=True)
    uploaded = ROOT / config["upload"]["uploaded_folder"]

    queued: list[Path] = []
    if not output_root.is_dir():
        return queued

    for clips_dir in output_root.rglob("clips_*"):
        if not clips_dir.is_dir():
            continue
        for video_file in sorted(clips_dir.iterdir()):
            if (not video_file.is_file()
                    or video_file.name.startswith(".")
                    or video_file.suffix.lower() not in {".mp4", ".mov", ".m4v"}):
                continue
            dest = pending / video_file.name
            if dest.exists() or (uploaded / video_file.name).exists():
                print(f"[main] Already queued or uploaded; skipping: {video_file.name}")
                continue
            shutil.copy2(str(video_file), str(dest))
            queued.append(dest)
            print(f"[main] Queued: {dest}")
    return queued


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the GTA 6 clipper and schedule hourly Instagram uploads."
    )
    parser.add_argument(
        "clipper_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to clipper.py (e.g. a YouTube/Twitch URL).",
    )
    parser.add_argument(
        "--no-schedule",
        action="store_true",
        help="Generate clips but do not enable the hourly uploader task.",
    )
    parser.add_argument(
        "--disable-schedule",
        action="store_true",
        help="Remove the scheduled uploader task and exit.",
    )
    known, _ = parser.parse_known_args()

    sys.path.insert(0, str(ROOT))
    from uploader.scheduler import enable_scheduler, disable_scheduler, is_enabled  # noqa: E402

    config = load_config()

    if known.disable_schedule:
        ok, err = disable_scheduler(config["scheduler"]["task_name"])
        if ok:
            print("[main] Scheduled uploader task removed.")
        else:
            print(f"[main] Could not remove task: {err}")
        return 0 if ok else 1

    if not known.clipper_args:
        print("No clipper arguments supplied. Example:")
        print('  python main.py "https://www.youtube.com/watch?v=VIDEO_ID"')
        print("  python main.py --disable-schedule")
        return 1

    rc = run_clipper(known.clipper_args)
    if rc != 0:
        print(f"[main] Clipper exited with code {rc}. Not scheduling uploader.")
        return rc

    queued = queue_clips_to_pending(config)

    if known.no_schedule:
        print(f"[main] {len(queued)} new clip(s) queued. Scheduler not enabled (--no-schedule).")
        return 0

    pending = ROOT / config["upload"]["pending_folder"]
    pending_count = sum(
        1 for path in pending.iterdir()
        if path.is_file() and path.suffix.lower() in {".mp4", ".mov", ".m4v"}
    ) if pending.is_dir() else 0
    if pending_count == 0:
        print("[main] No clips are waiting for upload. Nothing to schedule.")
        return 0

    ok, err = enable_scheduler(
        config["scheduler"]["task_name"],
        interval_hours=config["upload"].get("interval_hours", 1),
    )
    if not ok:
        print(f"[main] Failed to enable scheduled task: {err}")
        print(f"[main] {pending_count} clip(s) are in videos/pending/ waiting for a manual upload run.")
        return 1

    print(f"[main] {len(queued)} new clip(s) queued; {pending_count} clip(s) waiting for upload.")
    print(f"[main] Hourly uploader task '{config['scheduler']['task_name']}' enabled.")
    print("[main] The uploader will run every hour and process pending videos automatically.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

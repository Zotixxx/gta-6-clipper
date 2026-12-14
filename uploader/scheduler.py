"""Windows Task Scheduler integration.

Registers an hourly task that runs the Instagram uploader. Uses only
`schtasks.exe` (built into Windows) so there are no extra dependencies.
The task runs in the current user's interactive session so Chromium can
open a visible browser window.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
UPLOADER = ROOT / "uploader" / "upload.py"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.is_file():
    PYTHON = None  # fall back to `python` on PATH


def _python_cmd() -> str:
    if PYTHON:
        return f'"{PYTHON}"'
    return "python"


def _task_command(task_name: str) -> str:
    """The command the scheduled task executes, with cwd forced to ROOT."""
    # schtasks has no working-dir option, so wrap in cmd /c and cd first.
    return f'cmd /c "cd /d "{ROOT}" && {_python_cmd()} uploader\\upload.py"'


def task_exists(task_name: str) -> bool:
    r = subprocess.run(
        ["schtasks", "/query", "/tn", task_name],
        capture_output=True, text=True,
    )
    return r.returncode == 0


def current_windows_user() -> tuple[str | None, str | None]:
    try:
        result = subprocess.run(["whoami"], capture_output=True, text=True)
    except OSError as error:
        return None, f"Could not determine the current Windows user: {error}"

    account = result.stdout.strip()
    if result.returncode != 0 or not account:
        detail = result.stderr.strip() or result.stdout.strip()
        return None, detail or "Windows whoami returned no account name."
    return account, None


def enable_scheduler(task_name: str, interval_hours: int = 1) -> tuple[bool, str]:
    """Create (or update) the hourly scheduled task."""
    account, error = current_windows_user()
    if account is None:
        return False, error or "Could not determine the current Windows user."

    if task_exists(task_name):
        # Update the existing task so interval / command stay in sync.
        r = subprocess.run(
            ["schtasks", "/change", "/tn", task_name,
             "/tr", _task_command(task_name),
             "/ri", str(interval_hours),
             "/ru", account,
             "/rl", "LIMITED"],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            return False, r.stderr.strip() or r.stdout.strip()
    else:
        r = subprocess.run(
            [
                "schtasks", "/create",
                "/tn", task_name,
                "/tr", _task_command(task_name),
                "/sc", "hourly",
                "/mo", str(interval_hours),
                "/ru", account,
                "/rl", "LIMITED",
                "/it",            # interactive only - Chromium needs a display
                "/f",             # force overwrite if it somehow exists
            ],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            return False, r.stderr.strip() or r.stdout.strip()
    return True, ""


def disable_scheduler(task_name: str) -> tuple[bool, str]:
    r = subprocess.run(
        ["schtasks", "/delete", "/tn", task_name, "/f"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return False, r.stderr.strip() or r.stdout.strip()
    return True, ""


def is_enabled(task_name: str) -> bool:
    return task_exists(task_name)

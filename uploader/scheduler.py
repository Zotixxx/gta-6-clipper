"""Windows Task Scheduler integration.

Registers an hourly task that runs the Instagram uploader. Uses only
`schtasks.exe` (built into Windows) so there are no extra dependencies.
The task runs in the current user's interactive session so Chromium can
open a visible browser window.
"""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
UPLOADER_RUNNER = ROOT / "uploader_runner.py"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.is_file():
    PYTHON = None  # fall back to `python` on PATH


def _task_command() -> str:
    """Run the package-aware uploader entry point with absolute paths."""
    python = str(PYTHON) if PYTHON else "python"
    return f'"{python}" "{UPLOADER_RUNNER}"'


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


def _allow_battery_runs(task_name: str) -> tuple[bool, str]:
    escaped_name = task_name.replace("'", "''")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$task = Get-ScheduledTask -TaskName '{escaped_name}' -ErrorAction Stop; "
        "$task.Settings.DisallowStartIfOnBatteries = $false; "
        "$task.Settings.StopIfGoingOnBatteries = $false; "
        "$task.Settings.StartWhenAvailable = $true; "
        "Set-ScheduledTask -InputObject $task -ErrorAction Stop | Out-Null"
    )
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-EncodedCommand", encoded_script],
            capture_output=True, text=True,
        )
    except OSError as error:
        return False, f"Could not configure Task Scheduler battery settings: {error}"
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        return False, detail or "PowerShell could not configure Task Scheduler battery settings."
    return True, ""


def enable_scheduler(task_name: str, interval_hours: int = 1) -> tuple[bool, str]:
    """Create or replace the hourly scheduled task with the current action."""
    account, error = current_windows_user()
    if account is None:
        return False, error or "Could not determine the current Windows user."

    r = subprocess.run(
        [
            "schtasks", "/create",
            "/tn", task_name,
            "/tr", _task_command(),
            "/sc", "hourly",
            "/mo", str(interval_hours),
            "/ru", account,
            "/rl", "LIMITED",
            "/it",            # interactive only - Chromium needs a display
            "/f",             # replace the previous task definition
        ],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return False, r.stderr.strip() or r.stdout.strip()
    configured, error = _allow_battery_runs(task_name)
    if not configured:
        return False, error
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

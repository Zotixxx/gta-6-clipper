"""Persistent upload state tracker (JSON).

Tracks which videos have already been uploaded so the hourly scheduler
never re-uploads the same file. Keyed by a stable fingerprint of each file.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


class UploadState:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "uploaded": {}}

    def save(self) -> None:
        tmp = self.path.with_name(self.path.name + ".part")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def fingerprint(path: Path) -> str:
        """Stable id: relative path + size + mtime (good enough to detect re-runs)."""
        try:
            st = path.stat()
        except OSError:
            return ""
        h = hashlib.sha256()
        h.update(str(path).encode("utf-8"))
        h.update(str(st.st_size).encode("utf-8"))
        h.update(str(st.st_mtime).encode("utf-8"))
        return h.hexdigest()

    def is_uploaded(self, path: Path) -> bool:
        return self.fingerprint(path) in self._data.get("uploaded", {})

    def mark_uploaded(self, path: Path, instagram_shortcode: str | None = None) -> None:
        self._data.setdefault("uploaded", {})[self.fingerprint(path)] = {
            "path": str(path),
            "instagram_shortcode": instagram_shortcode,
            "uploaded_at": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        }
        self.save()

    def mark_failed(self, path: Path, reason: str) -> None:
        self._data.setdefault("failed", {})[self.fingerprint(path)] = {
            "path": str(path),
            "reason": reason,
            "failed_at": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        }
        self.save()

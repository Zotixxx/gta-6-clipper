"""Package-aware entry point for the scheduled Instagram uploader."""
from __future__ import annotations

import sys

from uploader.upload import main


if __name__ == "__main__":
    sys.exit(main())

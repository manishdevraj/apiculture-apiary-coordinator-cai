#!/usr/bin/env python3
"""CLI compatibility entrypoint forwarding to scripts/review_pr.py."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.review_pr import main

if __name__ == "__main__":
    sys.exit(main())

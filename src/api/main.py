"""Compatibility re-export for `src.api.main` pointing to `src.api.app`."""

from __future__ import annotations

from src.api.app import app, create_app

__all__ = ["app", "create_app"]

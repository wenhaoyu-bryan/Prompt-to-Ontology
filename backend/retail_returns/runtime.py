"""Shared local paths for the import utility and the HTTP application."""

from pathlib import Path

from .service import RetailReturnsService


BACKEND = Path(__file__).resolve().parents[1]
service = RetailReturnsService(
    BACKEND.parent / "sample-data" / "retail-returns",
    BACKEND / ".runtime" / "retail-returns" / "dataset.sqlite3",
)

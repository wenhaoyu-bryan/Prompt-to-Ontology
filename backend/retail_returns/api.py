"""Read-only entry point for the bundled returns comparison."""

import csv
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .service import Comparison, RetailReturnsService


BACKEND = Path(__file__).resolve().parents[1]
service = RetailReturnsService(
    BACKEND.parent / "sample-data" / "retail-returns",
    BACKEND / ".runtime" / "retail-returns" / "dataset.json",
)
router = APIRouter(prefix="/api/retail-returns", tags=["Retail returns"])
logger = logging.getLogger(__name__)


@router.get("/comparison")
def return_comparison() -> Comparison:
    try:
        return service.comparison()
    except (OSError, ValueError, KeyError, csv.Error, OverflowError):
        logger.exception("Retail returns dataset could not be loaded or evaluated")
        raise HTTPException(503, "Retail returns dataset unavailable") from None

"""Read-only endpoints for the bundled returns demo."""

import csv
import logging
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from .service import (
    Comparison,
    Eligibility,
    OrderLineNotFoundError,
    RetailReturnsService,
    ReturnBeforeOrderError,
    UtcTimestamp,
)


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


@router.get("/eligibility")
def return_eligibility(
    order_line_id: Annotated[str, Query(min_length=1)],
    requested_at: UtcTimestamp,
) -> Eligibility:
    try:
        return service.check_return_eligibility(order_line_id, requested_at)
    except OrderLineNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    except ReturnBeforeOrderError as exc:
        raise HTTPException(422, str(exc)) from None
    except (OSError, ValueError, KeyError, csv.Error, OverflowError):
        logger.exception("Retail returns dataset could not be loaded or evaluated")
        raise HTTPException(503, "Retail returns dataset unavailable") from None

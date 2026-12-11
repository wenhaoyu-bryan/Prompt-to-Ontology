"""Read-only endpoints for the bundled returns demo."""

import csv
import logging
from pathlib import Path
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from .bindings import DeliveryBindingError
from .service import (
    Comparison,
    Eligibility,
    EvaluationVersionUnavailableError,
    OrderLineNotFoundError,
    RetailReturnsService,
    ReturnBeforeOrderError,
    SnapshotRequestError,
    SnapshotUnavailableError,
    UtcTimestamp,
)


BACKEND = Path(__file__).resolve().parents[1]
service = RetailReturnsService(
    BACKEND.parent / "sample-data" / "retail-returns",
    BACKEND / ".runtime" / "retail-returns" / "dataset.sqlite3",
)
router = APIRouter(prefix="/api/retail-returns", tags=["Retail returns"])
logger = logging.getLogger(__name__)
DELIVERY_REQUIREMENT_ID = "RET-R02"


def delivery_coverage_error(error: DeliveryBindingError) -> HTTPException:
    return HTTPException(424, {
        "code": "requirement_not_covered",
        "requirement_id": DELIVERY_REQUIREMENT_ID,
        "issues": [issue.model_dump() for issue in error.issues],
    })


@router.get("/comparison")
def return_comparison() -> Comparison:
    try:
        return service.comparison()
    except DeliveryBindingError as exc:
        raise delivery_coverage_error(exc) from None
    except (OSError, ValueError, KeyError, csv.Error, OverflowError, sqlite3.Error):
        logger.exception("Retail returns dataset could not be loaded or evaluated")
        raise HTTPException(503, "Retail returns dataset unavailable") from None


@router.get("/eligibility")
def return_eligibility(
    order_line_id: Annotated[str, Query(min_length=1)],
    requested_at: UtcTimestamp,
    snapshot_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    evaluation_version: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> Eligibility:
    try:
        return service.check_return_eligibility(
            order_line_id, requested_at, snapshot_id=snapshot_id, evaluation_version=evaluation_version
        )
    except OrderLineNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    except (ReturnBeforeOrderError, SnapshotRequestError) as exc:
        raise HTTPException(422, str(exc)) from None
    except SnapshotUnavailableError as exc:
        raise HTTPException(410, str(exc)) from None
    except EvaluationVersionUnavailableError as exc:
        raise HTTPException(409, str(exc)) from None
    except DeliveryBindingError as exc:
        raise delivery_coverage_error(exc) from None
    except (OSError, ValueError, KeyError, csv.Error, OverflowError, sqlite3.Error):
        logger.exception("Retail returns dataset could not be loaded or evaluated")
        raise HTTPException(503, "Retail returns dataset unavailable") from None

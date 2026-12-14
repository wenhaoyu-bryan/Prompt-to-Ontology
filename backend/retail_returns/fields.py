"""Common identifiers, UTC timestamps and validation helpers."""

from datetime import datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, Field


def require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("Return records require UTC timestamps")
    return value


UtcTimestamp = Annotated[AwareDatetime, AfterValidator(require_utc)]
Key = Annotated[str, Field(min_length=1)]


def require_unique(values, label):
    if len(set(values)) != len(values):
        raise ValueError(f"Duplicate {label} in return dataset")

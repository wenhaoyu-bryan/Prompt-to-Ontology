"""Ordered requirements for a decision with incomplete facts."""

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Requirement:
    """None means the named fact is missing. False is evidence against the request."""

    key: str
    satisfied: bool | None
    reason: str
    unknown_reason: str = "missing_evidence"


@dataclass(frozen=True)
class Verdict:
    status: str
    reason_code: str
    failed: tuple[str, ...]
    missing: tuple[str, ...]


def decide(requirements: Iterable[Requirement], *, allow: str, deny: str, success: str) -> Verdict:
    """Known disqualifiers win over missing evidence. Preserve policy order for the primary reason."""
    facts = tuple(requirements)
    if not facts or any(not fact.key for fact in facts) or len({fact.key for fact in facts}) != len(facts):
        raise ValueError("A policy requires distinct, nonempty requirements")
    failed, missing = [], []
    for fact in facts:
        if fact.satisfied is False:
            failed.append(fact)
        elif fact.satisfied is None:
            missing.append(fact)
        elif fact.satisfied is not True:
            raise ValueError(f"Expected a boolean or missing fact for {fact.key}")
    if failed:
        status, reason = deny, failed[0].reason
    elif missing:
        status, reason = "unknown", missing[0].unknown_reason
    else:
        status, reason = allow, success
    return Verdict(status, reason, tuple(f.key for f in failed), tuple(f.key for f in missing))

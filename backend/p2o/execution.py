"""A read-only execution contract shared by clients and domain evaluators."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Generic, Literal, Protocol, Sequence, TypeVar

from pydantic import BaseModel


class SnapshotRequestError(ValueError):
    """The client supplied an invalid scope, subject, time or pin."""


class SubjectNotFoundError(LookupError):
    """The pinned source does not contain the requested business object."""


class SnapshotUnavailableError(LookupError):
    pass


class EvaluationVersionUnavailableError(LookupError):
    pass


@dataclass(frozen=True)
class Scope:
    workspace: str
    capability: str
    subject_type: str


@dataclass(frozen=True)
class ExecutionRequest:
    scope: Scope
    subject_ids: tuple[str, ...]
    requested_at: datetime
    snapshot_id: str | None = None
    evaluation_version: str | None = None

    def __post_init__(self):
        if not isinstance(self.subject_ids, tuple) or not self.subject_ids or any(
            not isinstance(key, str) or not key for key in self.subject_ids
        ):
            raise SnapshotRequestError("Provide at least one nonempty subject ID")
        if self.requested_at.utcoffset() != timedelta(0):
            raise SnapshotRequestError("Provide a UTC timestamp")
        if (self.snapshot_id is None) != (self.evaluation_version is None):
            raise SnapshotRequestError("Provide both snapshot_id and evaluation_version to replay a decision")
        if self.snapshot_id == "" or self.evaluation_version == "":
            raise SnapshotRequestError("Version pins cannot be empty")


class SnapshotProvenance(BaseModel):
    snapshot_id: str
    mapping_version: str
    evaluation_version: str


class Decision(Protocol):
    """Domain types retain their own status vocabulary and structured evidence."""

    @property
    def subject_id(self) -> str: ...

    @property
    def status(self) -> str: ...

    @property
    def reason_code(self) -> str: ...

    requested_at: datetime
    snapshot_id: str
    mapping_version: str
    evaluation_version: str

    @property
    def evidence(self) -> BaseModel: ...

    @property
    def missing_evidence(self) -> Sequence[str]: ...

    def model_dump(self, *, mode: Literal["json"]) -> dict: ...


D = TypeVar("D", bound=Decision)


@dataclass(frozen=True)
class ExecutionResult(Generic[D]):
    scope: Scope
    decisions: tuple[D, ...]

    def as_json(self) -> dict:
        return {
            "schema_version": "p2o.check.v1",
            "workspace": self.scope.workspace,
            "capability": self.scope.capability,
            "subject_type": self.scope.subject_type,
            "decisions": [decision.model_dump(mode="json") for decision in self.decisions],
        }


def execute(
    request: ExecutionRequest,
    *,
    scope: Scope,
    evaluation_version: str,
    resolve: Callable[[str | None], tuple[SnapshotProvenance, Callable[[str, datetime], D]]],
) -> ExecutionResult[D]:
    """Bind one snapshot for the entire batch. Never retry a missing pin against current data."""
    if request.scope != scope:
        raise SnapshotRequestError("Unsupported workspace, capability or subject type")
    if request.evaluation_version is not None and request.evaluation_version != evaluation_version:
        raise EvaluationVersionUnavailableError("This evaluation version is no longer available")
    source, decide = resolve(request.snapshot_id)
    if request.snapshot_id is not None and request.snapshot_id != source.snapshot_id:
        raise SnapshotUnavailableError("The requested snapshot is unavailable")
    if source.evaluation_version != evaluation_version:
        raise EvaluationVersionUnavailableError("The resolved evaluator does not match the capability")
    decisions = []
    for subject_id in request.subject_ids:
        decision = decide(subject_id, request.requested_at)
        if (
            decision.subject_id != subject_id
            or decision.requested_at != request.requested_at
            or decision.snapshot_id != source.snapshot_id
            or decision.mapping_version != source.mapping_version
            or decision.evaluation_version != source.evaluation_version
        ):
            raise ValueError("Decision does not match the resolved inputs")
        decisions.append(decision)
    return ExecutionResult(scope, tuple(decisions))

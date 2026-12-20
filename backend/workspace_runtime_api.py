"""Local package queries. Recording a rule review requires a separate opt-in."""

import os
import sqlite3
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from p2o.execution import (
    EvaluationVersionUnavailableError, SnapshotRequestError, SnapshotUnavailableError, SubjectNotFoundError,
)
from p2o.packages import installed_name, revision_name
from p2o.reviews import compare_revisions, decide_review, inspect_reviews
from p2o.runtime import adapter_for, check_workspace, parse_utc, workspace_json
from p2o.workspace import ApprovalRequired, Workspace, WorkspaceError


def shared_names(setting="P2O_SHARED_WORKSPACES") -> set[str]:
    # Never discover files in an implicit CLI home, even if an allowlist was set.
    if not Path(os.getenv("P2O_HOME", "")).is_absolute():
        return set()
    names = (item.strip() for item in os.getenv(setting, "").split(","))
    return {name for name in names if Workspace.valid_name(name)}


def local_only(request: Request, response: Response):
    # The rest of the demo permits cross-origin requests. Shared inputs are
    # for a loopback backend and its same-origin local web proxy only.
    response.headers["Cache-Control"] = "no-store"
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise HTTPException(422, "duplicate_parameter")
    if not shared_names() and not shared_names("P2O_GRAPH_ONTOLOGIES"):
        return
    origin = request.headers.get("origin")
    loopback = {"localhost", "127.0.0.1", "::1"}
    try:
        site = urlsplit(origin) if origin else None
        allowed = request.url.hostname in loopback and (
            site is None or (site.scheme in {"http", "https"} and site.hostname in loopback)
        )
    except ValueError:
        allowed = False
    if not allowed or request.headers.get("sec-fetch-site", "none") not in {"none", "same-origin"}:
        raise HTTPException(403, "local_only")


router = APIRouter(prefix="/api/runtime", tags=["Workspace runtime"], dependencies=[Depends(local_only)])


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str
    capability: Literal["return-eligibility", "release-readiness"]
    subject_id: str = Field(min_length=1)
    requested_at: str
    snapshot_id: str | None = None
    evaluation_version: str | None = None


@router.get("/workspaces")
def workspaces():
    entries = []
    for name in sorted(shared_names()):
        try:
            workspace = Workspace(name)
            with workspace.reader() as db:
                revision = workspace.approved(db)
                if not revision:
                    entries.append({"workspace": name, "error": "approval_required"})
                    continue
                domain = adapter_for(revision_name(workspace.resolve(db, revision=revision))).domain
        except (ValueError, OSError, sqlite3.Error):
            entries.append({"workspace": name, "error": "workspace_unavailable"})
        else:
            entries.append({"workspace": name, "capability": domain.capability, "subject_type": domain.subject_type,
                            "reviews_enabled": os.getenv("P2O_WORKSPACE_REVIEWS") == "1"})
    return {"workspaces": entries}


@router.get("/check")
def check(query: Annotated[Check, Query()]):
    if query.workspace not in shared_names():
        raise HTTPException(404, "workspace_unavailable")
    try:
        result = check_workspace(
            query.workspace, query.capability, (query.subject_id,), parse_utc(query.requested_at),
            query.snapshot_id, query.evaluation_version, approved=True,
        )
    except SnapshotRequestError:
        raise HTTPException(422, "invalid_request") from None
    except SubjectNotFoundError:
        raise HTTPException(404, "subject_not_found") from None
    except EvaluationVersionUnavailableError:
        raise HTTPException(409, "evaluator_unavailable") from None
    except SnapshotUnavailableError:
        raise HTTPException(410, "snapshot_unavailable") from None
    except ApprovalRequired:
        raise HTTPException(409, "approval_required") from None
    except WorkspaceError:
        raise HTTPException(404, "workspace_unavailable") from None
    except (ValueError, OSError, OverflowError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None

    decision = result.decisions[0]
    pinned = query.model_dump()
    pinned.update(snapshot_id=decision.snapshot_id, evaluation_version=decision.evaluation_version)
    return {**workspace_json(result), "web_path": "/workspace/check?" + urlencode(pinned)}


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str
    review_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=1, max_length=1000)


def _shared_runtime(name: str):
    # Inspecting proposals, reasons and private revisions needs a separate opt-in.
    if os.getenv("P2O_WORKSPACE_REVIEWS") != "1":
        raise HTTPException(403, "review_disabled")
    if name not in shared_names():
        raise HTTPException(404, "workspace_unavailable")
    try:
        return adapter_for(installed_name(name))(name)
    except (ValueError, OSError, sqlite3.Error):
        raise HTTPException(404, "workspace_unavailable") from None


RevisionId = Annotated[str, Query(pattern=r"^[0-9a-f]{64}$")]


@router.get("/comparison")
def comparison(workspace: str, revision: RevisionId, active: RevisionId):
    runtime = _shared_runtime(workspace)
    try:
        return compare_revisions(runtime, revision, active)
    except WorkspaceError:
        raise HTTPException(409, "revision_unavailable") from None
    except (ValueError, OSError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None


@router.get("/reviews")
def reviews(workspace: str):
    runtime = _shared_runtime(workspace)
    try:
        return inspect_reviews(runtime)
    except (ValueError, OSError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None


@router.post("/reviews")
def record_review(request: Request, body: ReviewDecision):
    # Only the same-origin local UI can record a review. Activation has no HTTP route.
    if (os.getenv("P2O_WORKSPACE_REVIEWS") != "1" or not request.headers.get("origin")
            or request.headers.get("sec-fetch-site") != "same-origin"
            or request.headers.get("x-p2o-review") != "1"):
        raise HTTPException(403, "review_disabled")
    runtime = _shared_runtime(body.workspace)
    if not body.reason.strip():
        raise HTTPException(422, "reason_required")
    try:
        return decide_review(runtime, body.review_id, body.decision, body.reason)
    except WorkspaceError:
        raise HTTPException(409, "review_conflict") from None
    except (ValueError, OSError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None

"""Resolve a single workspace and version before reading any model, facts or checks."""

import json
import os
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from p2o.execution import (
    EvaluationVersionUnavailableError, ExecutionRequest, SnapshotRequestError,
    SnapshotUnavailableError, SubjectNotFoundError, execute,
)
from p2o.packages import revision_name
from p2o.runtime import adapter_for, parse_utc, workspace_json
from release_readiness.service import CAPABILITY as RELEASE_READINESS
from p2o.workspace import ApprovalRequired, Workspace, WorkspaceError
from retail_returns.runtime import service
from retail_returns.service import RETURN_ELIGIBILITY, bind_returns
from workspace_runtime_api import local_only, shared_names

from . import release, returns
from .overview import ontology_overview
from .projection import ontology_graph

router = APIRouter(prefix="/api/runtime", tags=["Graph views"], dependencies=[Depends(local_only)])


class GraphQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str | None = None
    ontology: str | None = None
    capability: str | None = None
    subject_id: str | None = Field(None, min_length=1)
    requested_at: str | None = None
    snapshot_id: str | None = Field(None, min_length=1, max_length=128)
    evaluation_version: str | None = Field(None, min_length=1, max_length=128)


def ontology_names():
    # Generic workspaces do not have a package approval step. They require separate explicit opt-in.
    return shared_names("P2O_GRAPH_ONTOLOGIES") - shared_names()


@router.get("/graph-ontologies")
def shared_ontologies():
    return {"ontologies": sorted(ontology_names())}


def source_root(name):
    roots = json.loads(os.environ.get("P2O_GRAPH_SOURCE_ROOTS", "{}"))
    if isinstance(roots, dict) and isinstance(roots.get(name), str):
        path = Path(roots[name])
        if path.is_absolute():
            return path
    return None


class OverviewQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str
    snapshot_id: str | None = Field(None, min_length=1, max_length=128)
    compare_to: str | None = Field(None, min_length=1, max_length=128)
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)
    filter: Literal["all", "changed", "new-gaps", "effects", "gaps", "status"] = "all"


@router.get("/ontology-overview")
def overview(query: Annotated[OverviewQuery, Query()]):
    """Inspect a CLI snapshot and optionally compare it against an earlier baseline."""
    if query.workspace not in ontology_names():
        raise HTTPException(404, "workspace_unavailable")
    try:
        return ontology_overview(query.workspace, root=source_root(query.workspace),
                                 snapshot_id=query.snapshot_id, compare_to=query.compare_to,
                                 offset=query.offset, limit=query.limit, show=query.filter)
    except SnapshotUnavailableError:
        raise HTTPException(410, "snapshot_unavailable") from None
    except WorkspaceError:
        raise HTTPException(404, "workspace_unavailable") from None
    except (ValueError, OSError, KeyError, OverflowError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None


def evaluate(query, scope, binding, version):
    provenance, _ = binding
    if query.capability is not None and query.capability != scope.capability:
        raise SnapshotRequestError("Capability mismatch")
    if (query.snapshot_id is None) != (query.evaluation_version is None):
        raise SnapshotRequestError("Incomplete pin")
    if provenance.evaluation_version != version or query.evaluation_version not in (None, version):
        raise EvaluationVersionUnavailableError()
    if query.snapshot_id is not None and query.snapshot_id != provenance.snapshot_id:
        raise SnapshotUnavailableError()
    if query.subject_id is None and query.requested_at is None:
        return None
    if not query.subject_id or not query.requested_at or not query.capability:
        raise SnapshotRequestError("Incomplete subject")
    request = ExecutionRequest(scope, (query.subject_id,), parse_utc(query.requested_at),
                               query.snapshot_id, query.evaluation_version)
    return execute(request, scope=scope, evaluation_version=version, resolve=lambda _: binding)


def package_graph(query):
    workspace = Workspace(query.workspace)
    with workspace.reader() as db:
        approved = workspace.approved(db)
        if not approved:
            raise ApprovalRequired()
        adapter = adapter_for(revision_name(workspace.resolve(db, revision=approved)))(query.workspace)
        package = adapter.approved_package(db, query.snapshot_id)
        versions = workspace.approved_snapshots(db)
    binding = package.bind()
    result = evaluate(query, adapter.scope, binding, adapter.evaluation_version)
    project = {RETURN_ELIGIBILITY: returns.package_graph, RELEASE_READINESS: release.project}.get(adapter.domain)
    if not project:
        raise WorkspaceError("Unsupported projection")
    graph = project(package, result.decisions[0] if result else None)
    if result:
        # Shared links must never point to the standalone runtime's database.
        graph["decision"]["result"] = workspace_json(result)["decisions"][0]
    return dict(**graph, **binding[0].model_dump(), subject_type=adapter.scope.subject_type,
                capability=adapter.scope.capability, snapshots=versions)


@router.get("/graph")
def graph(query: Annotated[GraphQuery, Query()]):
    try:
        if (query.workspace is None) == (query.ontology is None):
            raise SnapshotRequestError("Choose one scope")
        if query.ontology == RETURN_ELIGIBILITY.workspace:
            snapshot = service.load_snapshot(query.snapshot_id, query.evaluation_version)
            binding = snapshot.provenance(), bind_returns(snapshot.dataset, snapshot.provenance())
            result = evaluate(query, RETURN_ELIGIBILITY, binding, binding[0].evaluation_version)
            return dict(**returns.project(snapshot, result.decisions[0] if result else None), **binding[0].model_dump(),
                        capability=RETURN_ELIGIBILITY.capability, subject_type=RETURN_ELIGIBILITY.subject_type)
        if query.workspace in ontology_names():
            if any(x is not None for x in (query.capability, query.requested_at, query.subject_id, query.evaluation_version)):
                raise SnapshotRequestError("No evaluator configured")
            return ontology_graph(query.workspace, query.snapshot_id, source_root(query.workspace))
        if query.workspace in shared_names():
            return package_graph(query)
        raise WorkspaceError("Workspace unavailable")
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
    except (ValueError, OSError, KeyError, OverflowError, sqlite3.Error):
        raise HTTPException(503, "source_unavailable") from None

"""HTTP boundary shared by the build workspace and MCP tools."""

import hmac
import os
from typing import Annotated

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, StringConstraints

from . import api
from .build import MAX_FILES, MAX_FILE_BYTES, MAX_UPLOAD_BYTES, BuildError, RetailBuildStore
from .build_inputs import BuildProposal


SourceId = Annotated[str, StringConstraints(pattern=r"^src-[0-9a-f]{32}$")]
BuildId = Annotated[str, StringConstraints(pattern=r"^build-[0-9a-f]{32}$")]
PreviewHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class CreateBuildRequest(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
    source_ids: Annotated[list[SourceId], Field(min_length=1, max_length=MAX_FILES)]


class PreviewBuildRequest(BaseModel):
    expected_revision: Annotated[int, Field(ge=1)]
    proposal: BuildProposal


class ReviewBuildRequest(BaseModel):
    revision: Annotated[int, Field(ge=1)]
    preview_hash: PreviewHash


def _build_enabled() -> str:
    token = os.environ.get("ONTOLOGY_BUILD_REVIEW_TOKEN", "")
    if not token:
        raise HTTPException(403, "Retail build is disabled. Configure ONTOLOGY_BUILD_REVIEW_TOKEN for a trusted local deployment")
    return token


def _authorize_publisher(authorization: Annotated[str | None, Header()] = None) -> None:
    token = _build_enabled()
    if not hmac.compare_digest((authorization or "").encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "The reviewer token is required to publish this version")


def _call(method: str, *args):
    try:
        return getattr(RetailBuildStore(api.service), method)(*args)
    except BuildError as error:
        raise HTTPException(error.status, str(error)) from None


router = APIRouter(
    prefix="/api/retail-returns/build",
    tags=["Retail Returns build"],
    dependencies=[Depends(_build_enabled)],
)


@router.post("/sources", status_code=201)
async def upload_sources(files: Annotated[list[UploadFile], File()]):
    if not files or len(files) > MAX_FILES:
        raise HTTPException(413, "Upload 1–8 source files")
    uploads = []
    total_bytes = 0
    for file in files:
        content = await file.read(MAX_FILE_BYTES + 1)
        total_bytes += len(content)
        if len(content) > MAX_FILE_BYTES or total_bytes > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Use at most 2 MiB per file and 8 MiB total")
        uploads.append((file.filename or "", content))
    return {"sources": _call("register", uploads)}


@router.post("/drafts", status_code=201)
def create_draft(request: CreateBuildRequest):
    return _call("create", request.goal, request.source_ids)


@router.get("/drafts")
def list_drafts(limit: Annotated[int, Query(ge=1, le=25)] = 10):
    return {"drafts": _call("list_recent", limit)}


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: BuildId):
    return _call("get", draft_id)


@router.post("/drafts/{draft_id}/preview")
def preview_draft(draft_id: BuildId, request: PreviewBuildRequest):
    return _call("preview", draft_id, request.expected_revision, request.proposal)


@router.post("/drafts/{draft_id}/submit")
def submit_draft(draft_id: BuildId, request: ReviewBuildRequest):
    return _call("submit", draft_id, request.revision, request.preview_hash)


@router.post("/drafts/{draft_id}/publish", dependencies=[Depends(_authorize_publisher)])
def publish_draft(draft_id: BuildId, request: ReviewBuildRequest):
    return _call("publish", draft_id, request.revision, request.preview_hash)

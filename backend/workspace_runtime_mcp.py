"""MCP adapters for the opt-in local workspace API. No filesystem access."""

import os
from typing import Any, Literal

import httpx
from mcp.server.mcpserver.exceptions import ToolError


async def _read(resource: str, params: dict):
    base = os.getenv("RETAIL_RETURNS_API_URL", "http://127.0.0.1:8765").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            response = await client.get(f"{base}/api/runtime/{resource}", params=params)
        if response.status_code == 422:
            raise ToolError("invalid_request. Check the UTC time, subject and version pair.")
        if response.status_code in (404, 409, 410, 503):
            detail = response.json().get("detail")
            if detail in ("approval_required", "workspace_unavailable", "subject_not_found", "evaluator_unavailable",
                          "snapshot_unavailable", "source_unavailable"):
                raise ToolError(detail)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            return data
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    raise ToolError("Workspace API unavailable.")


async def list_workspaces() -> dict[str, Any]:
    """List shared workspace names, capabilities and subject types. Skip unavailable entries."""
    data = await _read("workspaces", {})
    if not isinstance(data.get("workspaces"), list):
        raise ToolError("Workspace list unavailable.")
    return data


async def check_workspace(
    workspace: str,
    capability: Literal["return-eligibility", "release-readiness"],
    subject_id: str,
    requested_at: str,
    snapshot_id: str | None = None,
    evaluation_version: str | None = None,
) -> dict[str, Any]:
    """Check one order line ID or full commit SHA at an ISO UTC time in a listed workspace.

    Omit both pins for the latest approved revision or supply both for approved historical inputs. Read
    decisions[0] for the outcome, rule trace and evidence. Open web_url to verify.
    """
    params = dict(workspace=workspace, capability=capability, subject_id=subject_id, requested_at=requested_at)
    if (snapshot_id is None) != (evaluation_version is None):
        raise ToolError("Supply snapshot_id and evaluation_version together.")
    if snapshot_id is not None:
        params.update(snapshot_id=snapshot_id, evaluation_version=evaluation_version)
    data = await _read("check", params)
    if (data.get("schema_version") != "p2o.check.v1" or data.get("workspace") != workspace
            or data.get("capability") != capability or len(data.get("decisions") or []) != 1
            or not str(data.get("web_path")).startswith("/workspace/check?")):
        raise ToolError("Workspace decision unavailable.")
    web = os.getenv("RETAIL_RETURNS_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
    return {**data, "web_url": web + data["web_path"]}

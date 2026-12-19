"""Resolve named package checks for local and network clients without a web dependency."""

from datetime import datetime
import re

from .execution import ExecutionRequest, SnapshotRequestError


def adapter_for(name):
    # Fixed, lazy imports. Manifests never supply executable module names.
    if name == "retail-returns":
        from retail_returns.package import ReturnsWorkspace
        return ReturnsWorkspace
    if name == "release-readiness":
        from release_readiness.package import ReleaseWorkspace
        return ReleaseWorkspace
    raise ValueError(f"Unsupported package type: {name}")


def package_for(capability: str):
    if capability == "return-eligibility":
        return "retail-returns"
    if capability == "release-readiness":
        return "release-readiness"
    raise SnapshotRequestError("Unsupported capability")


def parse_utc(value: str) -> datetime:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise SnapshotRequestError("Expected a UTC timestamp such as 2026-12-06T12:00:00Z")


def check_workspace(workspace: str, capability: str, subject_ids: tuple[str, ...],
                    requested_at: datetime, snapshot_id=None, evaluation_version=None, *, approved=False):
    """Resolve only a known capability. The workspace verifies its own package and identity."""
    installed = adapter_for(package_for(capability))(workspace)
    request = ExecutionRequest(installed.scope, subject_ids, requested_at, snapshot_id, evaluation_version)
    return installed.check(request, approved=approved)


def workspace_json(result):
    output = result.as_json()
    # The legacy /returns route reads a different database. Only the server
    # knows which workspaces are shared and can issue a usable permalink.
    for decision in output["decisions"]:
        if "web_path" in decision:
            decision["web_path"] = None
    return output

"""Optional local browser handoff. The CLI stays offline without --open."""

from http.client import HTTPConnection, HTTPException
import json
import os
from urllib.parse import urlencode, urlsplit
import webbrowser

from .execution import SnapshotRequestError
from .runtime import workspace_json
from .workspace import WorkspaceError


def open_check(result):
    # The Vite origin also serves /api. Do not follow redirects or forward data to remote origins.
    origin = os.environ.get("P2O_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
    url = urlsplit(origin)
    if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.username is not None or url.path or url.query or url.fragment):
        raise SnapshotRequestError("P2O_WEB_URL must be a local HTTP origin")
    row, = result.decisions
    query = urlencode(dict(workspace=result.scope.workspace, capability=result.scope.capability,
                           subject_id=row.subject_id, requested_at=row.requested_at.isoformat(),
                           snapshot_id=row.snapshot_id, evaluation_version=row.evaluation_version))
    connection = HTTPConnection(url.hostname, url.port, timeout=5)
    try:
        connection.request("GET", "/api/runtime/check?" + query)
        response = connection.getresponse()
        if response.status != 200:
            raise WorkspaceError("Check the web server and P2O_SHARED_WORKSPACES before opening a decision")
        data = json.loads(response.read())
    except (OSError, HTTPException, json.JSONDecodeError) as exc:
        raise WorkspaceError("Cannot verify this decision via P2O_WEB_URL") from exc
    finally:
        connection.close()
    if not isinstance(data, dict) or any(data.get(k) != value for k, value in workspace_json(result).items()):
        raise WorkspaceError("Local web evidence differs from the CLI result")
    link = origin + "/workspace/check?" + query
    if not webbrowser.open(link, new=2):
        raise WorkspaceError("No browser available. Open " + link)

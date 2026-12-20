"""Expose the demo's read-only retail returns API over Streamable HTTP."""

import logging
import os

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .service import ORDER_LINE_NOT_FOUND, Eligibility, Key, UtcTimestamp


logger = logging.getLogger(__name__)


class EligibilityToolResult(Eligibility):
    web_url: str


async def check_return_eligibility(
    order_line_id: Key,
    requested_at: UtcTimestamp,
    snapshot_id: Key | None = None,
    evaluation_version: Key | None = None,
) -> EligibilityToolResult:
    """Evaluate a sample order line at the specified UTC date and time.

    Use the exact order line ID (for example, LINE-A) and an ISO 8601 UTC
    timestamp. Returns the decision, policy version, deadline, source record IDs,
    missing evidence, and a link to the same record in the web app. Omit both
    version arguments to use current data. Pass the snapshot ID and evaluation
    version together to recalculate from historical inputs.
    """
    api_base_url = os.environ.get("RETAIL_RETURNS_API_URL", "http://127.0.0.1:8765").rstrip("/")
    web_base_url = os.environ.get("RETAIL_RETURNS_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
    params = {"order_line_id": order_line_id, "requested_at": requested_at.isoformat()}
    if (snapshot_id is None) != (evaluation_version is None):
        raise ToolError("Supply snapshot_id and evaluation_version together.")
    if snapshot_id is not None and evaluation_version is not None:
        params.update(snapshot_id=snapshot_id, evaluation_version=evaluation_version)
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            response = await client.get(
                f"{api_base_url}/api/retail-returns/eligibility",
                params=params,
            )
        # An unregistered API route can also return 404.
        if response.status_code == 404 and response.json() == {"detail": ORDER_LINE_NOT_FOUND}:
            raise ToolError("Order line not found in the retail returns dataset.")
        if response.status_code == 409:
            raise ToolError("The selected evaluation version is unavailable. Use a request without versions to check current data.")
        if response.status_code == 410:
            raise ToolError("The selected data snapshot is unavailable. Use a request without versions to check current data.")
        if response.status_code == 422:
            raise ToolError("Use a UTC request timestamp on or after the order was placed.")
        response.raise_for_status()
        eligibility = Eligibility.model_validate_json(response.content)
    except (httpx.HTTPError, ValueError):
        logger.exception("Unable to read the retail returns eligibility API")
        raise ToolError("Retail returns eligibility is temporarily unavailable.") from None

    return EligibilityToolResult(
        **eligibility.model_dump(),
        web_url=f"{web_base_url}{eligibility.web_path}",
    )


def create_app():
    shared = os.getenv("P2O_WORKSPACE_TOOLS") == "1"
    server = MCPServer(
        "Prompt-to-Ontology" if shared else "Prompt-to-Ontology Retail Returns",
        instructions=(
            "Use list_workspaces and check_workspace for named CLI packages. "
            "check_return_eligibility always reads the separate retail demo."
            if shared else "Check eligibility for an order line and open its web URL to inspect the evidence."
        ),
    )
    annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    server.tool(title="Check return eligibility", annotations=annotations)(check_return_eligibility)
    if shared:
        from workspace_runtime_mcp import check_workspace, list_workspaces

        server.tool(title="List shared workspaces", annotations=annotations)(list_workspaces)
        server.tool(title="Check a shared workspace", annotations=annotations)(check_workspace)
    return server.streamable_http_app(stateless_http=True, json_response=True)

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


server = MCPServer(
    "Prompt-to-Ontology Retail Returns",
    instructions="Check eligibility for an order line and open its web URL to inspect the evidence.",
)


@server.tool(
    title="Check return eligibility",
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
)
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
    return server.streamable_http_app(stateless_http=True, json_response=True)

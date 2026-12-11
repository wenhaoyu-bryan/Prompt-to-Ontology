"""Expose the demo's read-only retail returns API over Streamable HTTP."""

import logging
import os
from typing import TypeVar

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from .policy_review import RequirementCoverage
from .service import Eligibility, Key, UtcTimestamp


logger = logging.getLogger(__name__)
ReturnModel = TypeVar("ReturnModel", bound=BaseModel)


class EligibilityToolResult(Eligibility):
    web_url: str


server = MCPServer(
    "Prompt-to-Ontology Retail Returns",
    instructions="Check eligibility and its evidence, or inspect requirement coverage when a binding is missing.",
)


def _snapshot_query(snapshot_id: str | None, evaluation_version: str | None) -> dict[str, str]:
    if snapshot_id is None and evaluation_version is None:
        return {}
    if snapshot_id is None or evaluation_version is None:
        raise ToolError("Supply snapshot_id and evaluation_version together.")
    return {"snapshot_id": snapshot_id, "evaluation_version": evaluation_version}


async def _read_returns(
    path: str, params: dict[str, str], result_model: type[ReturnModel],
) -> ReturnModel:
    api_base_url = os.environ.get("RETAIL_RETURNS_API_URL", "http://127.0.0.1:8765").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            response = await client.get(f"{api_base_url}/api/retail-returns/{path}", params=params)
        if response.status_code == 404 and path == "eligibility":
            raise ToolError("Order line not found in the retail returns dataset.")
        if response.status_code == 409:
            raise ToolError("The selected evaluation version is unavailable. Use a request without versions to check current data.")
        if response.status_code == 410:
            raise ToolError("The selected data snapshot is unavailable. Use a request without versions to check current data.")
        if response.status_code == 422:
            if path == "eligibility":
                raise ToolError("Use a UTC request timestamp on or after the order was placed.")
            raise ToolError("Invalid snapshot or evaluation version for the coverage report.")
        if response.status_code == 424:
            detail = response.json()["detail"]
            issues = "; ".join(f"{issue['code']}: {issue['message_en']}" for issue in detail["issues"])
            raise ToolError(
                f"{detail['code']} ({detail['requirement_id']}). {issues}. "
                "Call get_return_requirement_coverage to inspect the blocked checks."
            )
        response.raise_for_status()
        return result_model.model_validate_json(response.content)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        logger.exception("Unable to read the Retail Returns %s API", path)
        raise ToolError(f"Retail returns {path.replace('-', ' ')} is temporarily unavailable.") from None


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
    web_base_url = os.environ.get("RETAIL_RETURNS_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
    params = {
        "order_line_id": order_line_id,
        "requested_at": requested_at.isoformat(),
        **_snapshot_query(snapshot_id, evaluation_version),
    }
    eligibility = await _read_returns("eligibility", params, Eligibility)
    return EligibilityToolResult(
        **eligibility.model_dump(),
        web_url=f"{web_base_url}{eligibility.web_path}",
    )


@server.tool(
    title="Get return requirement coverage",
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
)
async def get_return_requirement_coverage(
    snapshot_id: Key | None = None,
    evaluation_version: Key | None = None,
) -> RequirementCoverage:
    """Check the delivery relationship, timestamp binding, and LINE-C acceptance case.

    Use this to distinguish a missing binding from a bound dataset that lacks
    a particular order's delivery record. Supply both versions for a pinned snapshot.
    """
    return await _read_returns(
        "requirement-coverage", _snapshot_query(snapshot_id, evaluation_version), RequirementCoverage
    )


def create_app():
    return server.streamable_http_app(stateless_http=True, json_response=True)

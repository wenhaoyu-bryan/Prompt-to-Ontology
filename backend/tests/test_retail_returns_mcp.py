"""Exercise the MCP protocol and compare its decisions to the web API."""

from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from starlette.testclient import TestClient

from retail_returns import api, mcp_server
from retail_returns.service import RetailReturnsService


REQUEST_TIME = "2026-12-06T12:00:00Z"
FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
TOOL_NAME = "check_return_eligibility"


class RetailReturnsMcpTests(unittest.TestCase):
    def rpc(self, method, params):
        response = self.mcp.post(
            "/mcp",
            headers=self.headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["result"]

    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        service = RetailReturnsService(FIXTURE, Path(temporary) / "dataset.json")
        self.enterContext(patch.object(api, "service", service))
        web_app = FastAPI()
        web_app.include_router(api.router)
        self.web = self.enterContext(TestClient(web_app))
        transport = httpx.ASGITransport(app=web_app)
        self.enterContext(patch.object(mcp_server.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport)))
        self.mcp = self.enterContext(TestClient(mcp_server.create_app(), base_url="http://127.0.0.1:8767"))
        self.headers = {"Accept": "application/json, text/event-stream"}
        initialized = self.rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "clientInfo": {"name": "retail-returns-test", "version": "1"},
            "capabilities": {},
        })
        self.headers["MCP-Protocol-Version"] = initialized["protocolVersion"]

    def test_lists_one_read_only_tool(self):
        tools = self.rpc("tools/list", {})["tools"]
        self.assertEqual([tool["name"] for tool in tools], [TOOL_NAME])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        self.assertFalse(tools[0]["annotations"]["destructiveHint"])

    def test_decisions_and_evidence_match_web_api(self):
        for order_line_id, status in [("LINE-A", "eligible"), ("LINE-B", "ineligible"), ("LINE-C", "unknown")]:
            with self.subTest(order_line_id=order_line_id):
                arguments = {"order_line_id": order_line_id, "requested_at": REQUEST_TIME}
                result = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": arguments})
                self.assertFalse(result["isError"], result)
                decision = result["structuredContent"]
                web_response = self.web.get("/api/retail-returns/eligibility", params=arguments)
                self.assertEqual(web_response.status_code, 200, web_response.text)
                self.assertEqual(decision["status"], status)
                self.assertTrue(decision.pop("web_url").endswith(decision["web_path"]))
                self.assertEqual(decision, web_response.json())

    def test_missing_order_is_a_tool_error(self):
        result = self.rpc("tools/call", {
            "name": TOOL_NAME,
            "arguments": {"order_line_id": "LINE-MISSING", "requested_at": REQUEST_TIME},
        })
        self.assertTrue(result["isError"])
        self.assertIn("Order line not found", result["content"][0]["text"])

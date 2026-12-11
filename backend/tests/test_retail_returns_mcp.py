"""Exercise the MCP protocol and compare its decisions to the web API."""

from functools import partial
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from starlette.testclient import TestClient

from retail_returns import api, mcp_server, policy_review
from retail_returns.service import RetailReturnsService


REQUEST_TIME = "2026-12-06T12:00:00Z"
FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
TOOL_NAME = "check_return_eligibility"
COVERAGE_TOOL_NAME = "get_return_requirement_coverage"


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
        self.temporary = Path(self.enterContext(TemporaryDirectory()))
        self.service = RetailReturnsService(FIXTURE, self.temporary / "dataset.sqlite3")
        self.enterContext(patch.object(api, "service", self.service))
        web_app = FastAPI()
        web_app.include_router(api.router)
        web_app.include_router(policy_review.router)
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

    def test_lists_read_only_tools(self):
        tools = self.rpc("tools/list", {})["tools"]
        self.assertEqual({tool["name"] for tool in tools}, {TOOL_NAME, COVERAGE_TOOL_NAME})
        for tool in tools:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])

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
                url = decision.pop("web_url")
                self.assertTrue(url.endswith(decision["web_path"]))
                params = parse_qs(urlsplit(url).query)
                self.assertEqual(params["snapshot_id"], [decision["snapshot_id"]])
                self.assertEqual(params["evaluation_version"], [decision["evaluation_version"]])
                self.assertEqual(decision, web_response.json())

    def test_mcp_recalculates_historical_inputs_after_import(self):
        arguments = {"order_line_id": "LINE-B", "requested_at": REQUEST_TIME}
        initial = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": arguments})["structuredContent"]
        self.assertEqual(initial["status"], "ineligible")

        source = self.temporary / "revised-source"
        shutil.copytree(FIXTURE, source)
        policies = source / "policies.json"
        book = json.loads(policies.read_text(encoding="utf-8"))
        next(policy for policy in book["versions"] if policy["policy_id"] == "RET-02")["return_window_days"] = 21
        policies.write_text(json.dumps(book), encoding="utf-8")
        self.service.import_dataset(source)

        current = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": arguments})["structuredContent"]
        self.assertEqual(current["status"], "eligible")
        self.assertNotEqual(current["snapshot_id"], initial["snapshot_id"])
        historic = {**arguments, "snapshot_id": initial["snapshot_id"], "evaluation_version": initial["evaluation_version"]}
        pinned = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": historic})["structuredContent"]
        self.assertEqual(pinned, initial)
        web = self.web.get("/api/retail-returns/eligibility", params=historic)
        self.assertEqual(web.status_code, 200, web.text)
        self.assertEqual(web.json(), {k: v for k, v in pinned.items() if k != "web_url"})

    def test_missing_order_is_a_tool_error(self):
        result = self.rpc("tools/call", {
            "name": TOOL_NAME,
            "arguments": {"order_line_id": "LINE-MISSING", "requested_at": REQUEST_TIME},
        })
        self.assertTrue(result["isError"])
        self.assertIn("Order line not found", result["content"][0]["text"])

    def test_distinguishes_unbound_delivery_time_from_missing_record(self):
        source = self.temporary / "binding-check"
        shutil.copytree(FIXTURE, source)
        bindings_file = source / "bindings.json"
        original = json.loads(bindings_file.read_text(encoding="utf-8"))
        bindings_file.write_text(json.dumps({k: v for k, v in original.items() if k != "delivery_time"}), encoding="utf-8")
        self.service.import_dataset(source)

        blocked = self.rpc("tools/call", {"name": COVERAGE_TOOL_NAME, "arguments": {}})
        self.assertFalse(blocked["isError"], blocked)
        report = blocked["structuredContent"]
        self.assertEqual(report, self.web.get("/api/retail-returns/requirement-coverage").json())
        self.assertEqual(report["status"], "not_covered")
        self.assertEqual(report["acceptance"]["status"], "blocked")
        self.assertIsNone(report["acceptance"]["actual_status"])
        failing_check = next(check for check in report["checks"] if check["id"] == "delivery_time")
        self.assertEqual(failing_check["message_zh"], "签收时间未绑定")

        lookup = {"name": TOOL_NAME, "arguments": {"order_line_id": "LINE-C", "requested_at": REQUEST_TIME}}
        blocked_lookup = self.rpc("tools/call", lookup)
        self.assertTrue(blocked_lookup["isError"])
        self.assertIn("delivery_time_unbound", blocked_lookup["content"][0]["text"])
        self.assertIsNone(blocked_lookup.get("structuredContent"))

        bindings_file.write_text(json.dumps(original), encoding="utf-8")
        self.service.import_dataset(source)
        covered = self.rpc("tools/call", {"name": COVERAGE_TOOL_NAME, "arguments": {}})["structuredContent"]
        decision = self.rpc("tools/call", lookup)["structuredContent"]
        self.assertEqual(covered["status"], "covered")
        self.assertEqual(covered["acceptance"]["status"], "passed")
        self.assertEqual(covered["acceptance"]["actual_status"], "unknown")
        self.assertEqual(covered["acceptance"]["web_path"], decision["web_path"])
        self.assertEqual((decision["status"], decision["reason_code"]), ("unknown", "missing_delivery"))
        self.assertEqual(decision["missing_evidence"], ["delivery_event"])

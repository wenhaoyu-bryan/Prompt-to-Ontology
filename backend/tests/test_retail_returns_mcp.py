"""Exercise the MCP protocol and compare its decisions to the web API."""

from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from starlette.testclient import TestClient

from main import app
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
        self.temporary = Path(self.enterContext(TemporaryDirectory()))
        self.service = RetailReturnsService(FIXTURE, self.temporary / "dataset.sqlite3")
        self.enterContext(patch.object(api, "service", self.service))
        # Use the real route table without starting the unrelated Neo4j lifespan.
        self.web = TestClient(app)
        self.addCleanup(self.web.close)
        transport = httpx.ASGITransport(app=app)
        self.enterContext(patch.object(mcp_server.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport)))
        self.mcp = self.enterContext(TestClient(mcp_server.create_app(), base_url="http://127.0.0.1:8767"))
        self.headers = {"Accept": "application/json, text/event-stream"}
        initialized = self.rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "clientInfo": {"name": "retail-returns-test", "version": "1"},
            "capabilities": {},
        })
        self.headers["MCP-Protocol-Version"] = initialized["protocolVersion"]

    def cli_decision(self, arguments):
        command = [
            sys.executable, "-B", "-m", "p2o", "check", "return-eligibility",
            "--db", str(self.service.store.path), "--line", arguments["order_line_id"],
            "--at", arguments["requested_at"], "--json",
        ]
        if "snapshot_id" in arguments:
            command += ["--snapshot-id", arguments["snapshot_id"], "--evaluation-version", arguments["evaluation_version"]]
        result = subprocess.run(
            command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        decision, = json.loads(result.stdout)["decisions"]
        return decision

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
                url = decision.pop("web_url")
                self.assertTrue(url.endswith(decision["web_path"]))
                params = parse_qs(urlsplit(url).query)
                self.assertEqual(params["snapshot_id"], [decision["snapshot_id"]])
                self.assertEqual(params["evaluation_version"], [decision["evaluation_version"]])
                self.assertEqual(decision, web_response.json())
                self.assertEqual(self.cli_decision(arguments), decision)

    def test_mcp_recalculates_historical_inputs_after_import(self):
        arguments = {"order_line_id": "LINE-B", "requested_at": REQUEST_TIME}
        initial = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": arguments})["structuredContent"]
        self.assertEqual(initial["status"], "ineligible")

        source = self.temporary / "revised-source"
        shutil.copytree(FIXTURE, source)
        for name in ("questions.json", "rules.json", "gold.json"):
            (source / name).unlink()
        policies = source / "policies.json"
        book = json.loads(policies.read_text(encoding="utf-8"))
        next(policy for policy in book["versions"] if policy["policy_id"] == "RET-02")["return_window_days"] = 21
        policies.write_text(json.dumps(book), encoding="utf-8")
        self.service.import_dataset(source)
        shutil.rmtree(source)
        self.enterContext(patch.object(api, "service", RetailReturnsService(source, self.temporary / "dataset.sqlite3")))

        current = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": arguments})["structuredContent"]
        self.assertEqual(current["status"], "eligible")
        self.assertNotEqual(current["snapshot_id"], initial["snapshot_id"])
        historic = {**arguments, "snapshot_id": initial["snapshot_id"], "evaluation_version": initial["evaluation_version"]}
        pinned = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": historic})["structuredContent"]
        self.assertEqual(pinned, initial)
        for lookup, result in ((arguments, current), (historic, pinned)):
            self.assertEqual(self.cli_decision(lookup), {k: v for k, v in result.items() if k != "web_url"})
        web = self.web.get("/api/retail-returns/eligibility", params=historic)
        self.assertEqual(web.status_code, 200, web.text)
        self.assertEqual(web.json(), {k: v for k, v in pinned.items() if k != "web_url"})
        for pin in ({}, {key: historic[key] for key in ("snapshot_id", "evaluation_version")}):
            missing = {**arguments, **pin, "order_line_id": "LINE-C"}
            result = self.rpc("tools/call", {"name": TOOL_NAME, "arguments": missing})["structuredContent"]
            self.assertEqual((result["status"], result["reason_code"]), ("unknown", "missing_delivery"))
            self.assertEqual(self.cli_decision(missing), {k: v for k, v in result.items() if k != "web_url"})
            self.assertEqual(self.web.get("/api/retail-returns/eligibility", params=missing).json(),
                             {k: v for k, v in result.items() if k != "web_url"})

    def test_missing_api_route_is_not_reported_as_a_missing_order(self):
        with patch.dict(os.environ, {"RETAIL_RETURNS_API_URL": "http://testserver/missing-prefix"}):
            result = self.rpc("tools/call", {
                "name": TOOL_NAME,
                "arguments": {"order_line_id": "LINE-B", "requested_at": REQUEST_TIME},
            })
        self.assertTrue(result["isError"])
        self.assertIn("temporarily unavailable", result["content"][0]["text"])

    def test_missing_order_is_a_tool_error(self):
        result = self.rpc("tools/call", {
            "name": TOOL_NAME,
            "arguments": {"order_line_id": "LINE-MISSING", "requested_at": REQUEST_TIME},
        })
        self.assertTrue(result["isError"])
        self.assertIn("Order line not found", result["content"][0]["text"])

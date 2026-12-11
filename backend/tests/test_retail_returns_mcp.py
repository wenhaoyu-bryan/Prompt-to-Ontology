"""Exercise the MCP protocol and compare its decisions to the web API."""

from functools import partial
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from starlette.testclient import TestClient

from retail_returns import api, build_api, mcp_server, policy_review
from retail_returns.service import RetailReturnsService
from tests.test_retail_build_inputs import POLICY_TWO, build_fixture


REQUEST_TIME = "2026-12-06T12:00:00Z"
FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
TOOL_NAME = "check_return_eligibility"
COVERAGE_TOOL_NAME = "get_return_requirement_coverage"
BUILD_API = "/api/retail-returns/build"
REVIEW_HEADERS = {"Authorization": "Bearer test-retail-build-reviewer"}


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
        self.enterContext(patch.dict(os.environ, {"ONTOLOGY_BUILD_REVIEW_TOKEN": "test-retail-build-reviewer"}))
        web_app = FastAPI()
        web_app.include_router(api.router)
        web_app.include_router(build_api.router)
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

    def test_lists_read_and_staging_tools_but_no_publish_tool(self):
        tools = self.rpc("tools/list", {})["tools"]
        readonly = {TOOL_NAME, COVERAGE_TOOL_NAME, "get_build_status"}
        staging = {"create_ontology_draft", "preview_ontology_change", "request_review"}
        self.assertEqual({tool["name"] for tool in tools}, readonly | staging)
        for tool in tools:
            self.assertEqual(tool["annotations"]["readOnlyHint"], tool["name"] in readonly)
            self.assertFalse(tool["annotations"]["destructiveHint"])

    def call_tool(self, name, **arguments):
        return self.rpc("tools/call", {"name": name, "arguments": arguments})

    def tool_content(self, name, **arguments):
        result = self.call_tool(name, **arguments)
        self.assertFalse(result["isError"], result)
        return result["structuredContent"]

    def upload_draft(self, days=14):
        proposal, sources = build_fixture()
        if days != 14:
            name, sop = sources["src-sop"]
            updated = POLICY_TWO.replace("14 days", f"{days} days")
            sources["src-sop"] = (name, sop.decode().replace(POLICY_TWO, updated).encode())
            proposal["policies"][1]["return_window_days"] = days
            proposal["policy_evidence"]["R-TWO"] = updated
            proposal["acceptance"][1].update(expected_status="eligible", expected_reason_code="within_window")
        response = self.web.post(
            f"{BUILD_API}/sources", files=[("files", source) for source in sources.values()]
        )
        self.assertEqual(response.status_code, 201, response.text)
        registered = response.json()["sources"]
        ids = {old: row["id"] for old, row in zip(sources, registered, strict=True)}
        proposal["files"] = {role: ids[source_id] for role, source_id in proposal["files"].items()}
        draft = self.tool_content("create_ontology_draft", goal="Review fulfillment evidence and return policies", source_ids=list(ids.values()))
        return draft, proposal

    def stage(self, draft, proposal):
        return self.tool_content(
            "preview_ontology_change", draft_id=draft["id"], expected_revision=draft["revision"], proposal=proposal,
        )

    def submit_args(self, previewed):
        return {"revision": previewed["revision"], "preview_hash": previewed["preview"]["hash"]}

    def publish(self, submitted, headers=REVIEW_HEADERS):
        return self.web.post(
            f"{BUILD_API}/drafts/{submitted['id']}/publish", json=self.submit_args(submitted), headers=headers,
        )

    def test_build_tools_stage_results_require_review_and_publish_the_same_snapshot_to_web_and_mcp(self):
        initial = self.tool_content(TOOL_NAME, order_line_id="LINE-B", requested_at=REQUEST_TIME)
        draft, proposal = self.upload_draft()
        status = self.tool_content("get_build_status", draft_id=draft["id"])
        self.assertTrue(status["review_url"].endswith(f"/returns/build?draft={draft['id']}"))
        tracking = next(row for row in status["sources"] if row["name"] == "tracking.csv")
        self.assertIn("event_ts", tracking["columns"])

        unmapped = json.loads(json.dumps(proposal))
        del unmapped["mappings"]["fulfillment_events"]["event_at"]
        blocked = self.stage(draft, unmapped)
        self.assertIn("delivery_time_unbound", {issue["code"] for issue in blocked["preview"]["issues"]})
        failed = self.call_tool("request_review", draft_id=blocked["id"], **self.submit_args(blocked))
        self.assertTrue(failed["isError"])
        self.assertEqual(self.publish(blocked).status_code, 422)

        reviewed = self.stage(blocked, proposal)
        self.assertEqual(reviewed["preview"]["issues"], [])
        self.assertEqual(reviewed["preview"]["policy_sources"]["R-TWO"]["file"], "policy.md")
        self.assertTrue(all(case["passed"] for case in reviewed["preview"]["cases"]))
        self.assertTrue(self.call_tool("preview_ontology_change",
            draft_id=draft["id"], expected_revision=blocked["revision"], proposal=proposal,
        )["isError"])
        self.assertEqual(self.publish(reviewed).status_code, 409)
        submitted = self.tool_content("request_review", draft_id=reviewed["id"], **self.submit_args(reviewed))
        self.assertEqual(submitted["status"], "submitted")
        self.assertEqual(self.tool_content(TOOL_NAME, order_line_id="LINE-B", requested_at=REQUEST_TIME), initial)
        self.assertEqual(self.publish(submitted, {}).status_code, 401)
        self.assertEqual(self.publish(submitted, {"Authorization": "Bearer wrong"}).status_code, 401)
        published = self.publish(submitted)
        self.assertEqual(published.status_code, 200, published.text)
        first_snapshot = published.json()["snapshot_id"]
        self.assertEqual(self.publish(submitted).json()["snapshot_id"], first_snapshot)

        arguments = {"order_line_id": "LB", "requested_at": REQUEST_TIME}
        first = self.tool_content(TOOL_NAME, **arguments)
        self.assertEqual((first["status"], first["snapshot_id"]), ("ineligible", first_snapshot))
        self.assertEqual(first["evidence"]["delivery"], {"file": "tracking.csv", "record_id": "EB"})
        self.assertEqual(first["evidence"]["policy"], {"file": "policy.md", "record_id": "R-TWO"})
        coverage = self.tool_content(COVERAGE_TOOL_NAME)
        self.assertEqual(coverage["status"], "covered")
        self.assertEqual(coverage["acceptance"]["order_line_id"], "LC")
        self.assertEqual(coverage["acceptance"]["reason_code"], "missing_delivery")

        later_draft, revised_proposal = self.upload_draft(days=21)
        previewed = self.stage(later_draft, revised_proposal)
        impacts = {case["order_line_id"]: case for case in previewed["preview"]["impact"]}
        self.assertEqual((impacts["LB"]["before"]["status"], impacts["LB"]["after"]["status"]), ("ineligible", "eligible"))
        self.assertEqual(impacts["LC"]["after"]["reason_code"], "missing_delivery")
        later_submission = self.tool_content("request_review", draft_id=previewed["id"], **self.submit_args(previewed))
        self.assertEqual(self.tool_content(TOOL_NAME, **arguments), first)
        latest = self.publish(later_submission)
        self.assertEqual(latest.status_code, 200, latest.text)
        latest_snapshot = latest.json()["snapshot_id"]
        second = self.tool_content(TOOL_NAME, **arguments)
        self.assertEqual((second["status"], second["snapshot_id"]), ("eligible", latest_snapshot))
        self.assertEqual(second["evidence"]["delivery"], first["evidence"]["delivery"])
        web = self.web.get("/api/retail-returns/eligibility", params=arguments).json()
        self.assertEqual(web, {key: value for key, value in second.items() if key != "web_url"})
        self.assertEqual(self.tool_content(TOOL_NAME, **arguments, snapshot_id=first_snapshot,
            evaluation_version=first["evaluation_version"]), first)

    def test_build_gate_and_stale_review_cannot_replace_a_newer_active_snapshot(self):
        with patch.dict(os.environ, {"ONTOLOGY_BUILD_REVIEW_TOKEN": ""}):
            response = self.web.post(f"{BUILD_API}/sources", files={"files": ("fake.csv", b"event_ts\n")})
            self.assertEqual(response.status_code, 403, response.text)
        queued = []
        for _ in range(2):
            draft, proposal = self.upload_draft()
            previewed = self.stage(draft, proposal)
            queued.append(self.tool_content("request_review", draft_id=previewed["id"], **self.submit_args(previewed)))
        first = self.publish(queued[0]).json()
        obsolete = self.publish(queued[1])
        self.assertEqual(obsolete.status_code, 409, obsolete.text)
        self.assertEqual(self.service.load_snapshot().snapshot_id, first["snapshot_id"])

    def test_recent_drafts_keep_progress_and_source_metadata_after_restart(self):
        path = f"{BUILD_API}/drafts"
        self.assertEqual(self.web.get(path).json(), {"drafts": []})
        self.assertEqual(self.web.get(path, params={"limit": 26}).status_code, 422)
        with patch.dict(os.environ, {"ONTOLOGY_BUILD_REVIEW_TOKEN": ""}):
            self.assertEqual(self.web.get(path).status_code, 403)

        first, proposal = self.upload_draft()
        legacy, _ = self.upload_draft()
        self.assertEqual(self.web.get(path).json()["drafts"][0]["id"], legacy["id"])
        del proposal["mappings"]["fulfillment_events"]["event_at"]
        blocked = self.stage(first, proposal)
        self.assertEqual(self.web.get(path).json()["drafts"][0]["id"], first["id"])

        restarted = RetailReturnsService(FIXTURE, self.service.store.path)
        with sqlite3.connect(restarted.store.path) as connection:
            connection.execute(
                """UPDATE retail_build_drafts SET record = json_remove(record, '$.updated_at')
                   WHERE id = ?""",
                (legacy["id"],),
            )
        with patch.object(api, "service", restarted):
            response = self.web.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            recent, older = response.json()["drafts"]
            self.assertEqual(
                self.web.get(path, params={"limit": 1}).json()["drafts"], [recent],
            )
            details = self.web.get(f"{path}/{recent['id']}").json()

        self.assertEqual((older["id"], older["updated_at"]), (legacy["id"], None))
        self.assertEqual((recent["id"], recent["status"], recent["revision"]), (first["id"], "draft", 2))
        self.assertEqual(recent["updated_at"], details["updated_at"])
        self.assertIsNotNone(recent["updated_at"])
        self.assertTrue(recent["has_preview"])
        self.assertEqual(recent["blocking_issues"], blocked["preview"]["issues"])
        self.assertIn("delivery_time_unbound", {issue["code"] for issue in recent["blocking_issues"]})
        self.assertEqual(details["proposal"]["files"], proposal["files"])
        self.assertEqual(
            recent["sources"],
            [{key: source[key] for key in ("id", "name", "kind")} for source in details["sources"]],
        )
        self.assertNotIn("proposal", recent)
        self.assertNotIn("preview", recent)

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

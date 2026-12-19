"""A real CLI install, the full HTTP app and Streamable HTTP tools share one read-only check."""

from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from starlette.testclient import TestClient

from main import app
from p2o import cli
from retail_returns import mcp_server


SAMPLE = Path(__file__).resolve().parents[2] / "sample-data"
SHOP = dict(workspace="shop", capability="return-eligibility", subject_id="LINE-B",
            requested_at="2026-12-06T12:00:00Z")
PROJECT = dict(workspace="project", capability="release-readiness",
               subject_id="a0f4aa7d964f4c8195c251311f4697fe2756782e", requested_at="2026-12-14T06:00:00Z")
CHECK = "/api/runtime/check"


class SharedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "P2O_HOME": str(self.root), "P2O_SHARED_WORKSPACES": "shop, project",
            "P2O_WORKSPACE_TOOLS": "1", "RETAIL_RETURNS_API_URL": "http://127.0.0.1:8765",
            "RETAIL_RETURNS_WEB_URL": "http://127.0.0.1:5173",
        }))
        self.shop = self.root / "retail"
        shutil.copytree(SAMPLE / "retail-returns", self.shop)
        self.cli("package", "install", self.shop, "--workspace", "shop")
        self.cli("package", "install", SAMPLE / "release-readiness", "--workspace", "project")
        self.approve("shop")
        self.approve("project")
        self.web = TestClient(app, base_url="http://127.0.0.1:8765")
        self.addCleanup(self.web.close)
        client = partial(httpx.AsyncClient, transport=httpx.ASGITransport(app=app))
        self.enterContext(patch.object(mcp_server.httpx, "AsyncClient", client))
        self.mcp = self.enterContext(TestClient(mcp_server.create_app(), base_url="http://127.0.0.1:8767"))
        self.headers = {"Accept": "application/json, text/event-stream"}
        init = self.rpc("initialize", {
            "protocolVersion": "2025-06-18", "clientInfo": {"name": "workspace-test", "version": "1"},
            "capabilities": {},
        })
        self.headers["MCP-Protocol-Version"] = init["protocolVersion"]

    def cli(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = cli.main([*map(str, args), "--json"])
        self.assertEqual(result, 0, err.getvalue())
        return json.loads(out.getvalue())

    def approve(self, name):
        revision = self.cli("package", "show", "--workspace", name)["revision"]
        result = self.cli("package", "approve", "--workspace", name, "--revision", revision)
        self.assertEqual(result["approved_revision"], revision)
        return revision

    def rpc(self, method, params):
        response = self.mcp.post("/mcp", headers=self.headers,
                                 json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["result"]

    def call(self, params):
        return self.rpc("tools/call", {"name": "check_workspace", "arguments": params})

    def compare(self, params):
        flags = []
        if "snapshot_id" in params:
            flags = ["--snapshot-id", params["snapshot_id"], "--evaluation-version", params["evaluation_version"]]
        result = self.cli("check", params["capability"], "--approved", "--workspace", params["workspace"],
                          "--line" if params["capability"] == "return-eligibility" else "--commit",
                          params["subject_id"], "--at", params["requested_at"], *flags)
        web = self.web.get(CHECK, params=params)
        self.assertEqual(web.status_code, 200, web.text)
        self.assertEqual(web.headers["Cache-Control"], "no-store")
        tool = self.call(params)
        self.assertFalse(tool["isError"], tool)
        data = tool["structuredContent"]
        url = data.pop("web_url")
        self.assertEqual(data, web.json())
        self.assertEqual(url, "http://127.0.0.1:5173" + data.pop("web_path"))
        self.assertEqual(data, result)
        self.assertEqual(urlsplit(url).path, "/workspace/check")
        pin = dict(httpx.QueryParams(urlsplit(url).query))
        row = result["decisions"][0]
        self.assertEqual(pin, {**params, "snapshot_id": row["snapshot_id"],
                               "evaluation_version": row["evaluation_version"]})
        return row, pin

    def test_only_explicit_shares_are_visible_and_reads_do_not_write(self):
        self.cli("package", "install", self.shop, "--workspace", "private")
        tools = self.rpc("tools/list", {})["tools"]
        self.assertEqual({tool["name"] for tool in tools},
                         {"check_return_eligibility", "check_workspace", "list_workspaces"})
        self.assertTrue(all(tool["annotations"]["readOnlyHint"] for tool in tools))
        listed = self.rpc("tools/call", {"name": "list_workspaces", "arguments": {}})["structuredContent"]
        self.assertEqual(listed, self.web.get("/api/runtime/workspaces").json())
        self.assertEqual([entry["workspace"] for entry in listed["workspaces"]], ["project", "shop"])
        db = self.root / "workspaces/shop.sqlite3"
        before = db.read_bytes()
        self.compare(SHOP)
        self.assertEqual(db.read_bytes(), before)
        for env in ({"P2O_HOME": ""}, {"P2O_HOME": "relative"}, {"P2O_SHARED_WORKSPACES": ""},
                    {"P2O_SHARED_WORKSPACES": "../secrets, /some/path"}):
            with patch.dict(os.environ, env):
                self.assertEqual(self.web.get("/api/runtime/workspaces").json(), {"workspaces": []})
                self.assertEqual(self.web.get(CHECK, params=SHOP).status_code, 404)
        for headers in ({"Origin": "https://unrelated.example"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Host": "unrelated.example"}):
            self.assertEqual(self.web.get(CHECK, params=SHOP, headers=headers).status_code, 403)

    def test_current_pinned_unknown_and_rollback(self):
        old, pin = self.compare(SHOP)
        c = dict(SHOP, subject_id="LINE-C")
        unknown, old_c = self.compare(c)
        self.assertEqual((old["status"], unknown["status"]), ("ineligible", "unknown"))
        revision = self.cli("package", "show", "--workspace", "shop")["revision"]
        # Model an independent second package with no optional test set.
        for name in ("questions.json", "gold.json", "rules.json"):
            (self.shop / name).unlink()
        path = self.shop / "policies.json"
        path.write_text(path.read_text().replace('"return_window_days": 14', '"return_window_days": 21'))
        rules = (SAMPLE / "rule-examples/retail-returns.json").read_text()
        (self.shop / "decision-rules.json").write_text(rules.replace('"value": 14', '"value": 21'))
        local = self.cli("package", "replace", self.shop, "--workspace", "shop")
        # Even a caller who knows the candidate snapshot cannot bypass review.
        self.assertEqual(self.compare(SHOP)[0], old)
        secret = dict(pin, snapshot_id=local["snapshot_id"])
        self.assertEqual(self.web.get(CHECK, params=secret).status_code, 410)
        self.assertTrue(self.call(secret)["isError"])
        err = StringIO()
        with redirect_stderr(err):
            code = cli.main(["package", "approve", "--workspace", "shop", "--revision", revision, "--json"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(err.getvalue())["error"]["code"], "workspace_error")
        self.assertEqual(self.compare(SHOP)[0], old)
        self.approve("shop")
        new, new_pin = self.compare(SHOP)
        self.assertEqual(new["status"], "eligible")
        self.assertEqual(new["rule_evaluation"]["results"][0]["outcome"], "passed")
        self.assertEqual(new["evidence"]["delivery"]["record_id"], "EV-B-DEL")
        self.assertNotEqual(new["snapshot_id"], old["snapshot_id"])
        self.assertEqual(self.compare(pin)[0], old)
        self.assertEqual(self.compare(old_c)[0], unknown)
        missing = self.compare(c)[0]
        self.assertEqual((missing["status"], missing["missing_evidence"]), ("unknown", ["delivery_event"]))
        self.cli("package", "rollback", "--workspace", "shop", "--revision", revision)
        self.assertEqual(self.compare(SHOP)[0], new)
        self.approve("shop")
        self.assertEqual(self.compare(SHOP)[0], old)
        self.assertEqual(self.compare(new_pin)[0], new)

    def test_release_rule_and_history(self):
        old, pin = self.compare(PROJECT)
        self.assertEqual(old["reason_code"], "version_already_released")
        project = self.root / "repo"
        shutil.copytree(SAMPLE / "release-readiness", project)
        (project / "expected.json").unlink()
        shutil.copy(SAMPLE / "rule-examples/release-readiness.json", project / "decision-rules.json")
        self.cli("package", "replace", project, "--workspace", "project")
        self.assertEqual(self.compare(PROJECT)[0], old)
        self.approve("project")
        row, _ = self.compare(PROJECT)
        self.assertIn("rule:minimum_checks", row["failed_requirements"])
        self.assertEqual(row["rule_evaluation"]["results"][0]["outcome"], "failed")
        self.assertEqual(self.compare(pin)[0], old)

    def test_legacy_workspace_needs_explicit_approval_and_reads_never_migrate(self):
        self.cli("package", "install", self.shop, "--workspace", "existing")
        db = self.root / "workspaces/existing.sqlite3"
        before = db.read_bytes()
        with patch.dict(os.environ, {"P2O_SHARED_WORKSPACES": "existing"}):
            params = dict(SHOP, workspace="existing")
            listed = self.web.get("/api/runtime/workspaces").json()["workspaces"]
            self.assertEqual(listed, [{"workspace": "existing", "error": "approval_required"}])
            self.assertEqual(self.web.get(CHECK, params=params).status_code, 409)
            self.assertTrue(self.call(params)["isError"])
            self.assertEqual(db.read_bytes(), before)
            self.approve("existing")
            self.assertEqual(self.compare(params)[0]["status"], "ineligible")
            approved_bytes = db.read_bytes()
            self.approve("existing")
            self.assertEqual(db.read_bytes(), approved_bytes)

    def test_approved_release_rules_change_outcome_on_the_same_capture(self):
        project = self.root / "policy"
        project.mkdir()
        for filename in ("policy.json", "p2o.json"):
            shutil.copy(SAMPLE / "release-readiness" / filename, project)
        shutil.copy(SAMPLE / "rule-examples/evidence-before-v0.5.0.json", project / "evidence.json")
        params = dict(PROJECT, subject_id="970740b35489ba73781bef27eb0de1cc677f9c4a",
                      requested_at="2026-12-14T17:00:15.001608Z")
        expected = dict(commit=params["subject_id"], version="0.5.0", status="ready",
                        reason_code="publication_checks_passed", failed_requirements=[],
                        missing_evidence=[], run_id=49340935671)
        (project / "expected.json").write_text(json.dumps(expected))
        self.cli("package", "replace", project, "--workspace", "project")
        self.approve("project")
        ready, pin = self.compare(params)
        self.assertEqual(ready["status"], "ready")
        shutil.copy(SAMPLE / "rule-examples/release-readiness.json", project / "decision-rules.json")
        expected.update(status="blocked", reason_code="rule_failed:minimum_checks",
                        failed_requirements=["rule:minimum_checks"])
        (project / "expected.json").write_text(json.dumps(expected))
        self.cli("package", "replace", project, "--workspace", "project")
        self.assertEqual(self.compare(params)[0], ready)
        self.approve("project")
        blocked, _ = self.compare(params)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["evidence"], ready["evidence"])
        self.assertEqual(blocked["rule_evaluation"]["results"][0]["facts"]["required_check_count"], 4)
        self.assertEqual(self.compare(pin)[0], ready)

    def test_invalid_requests_never_fall_back(self):
        for changes, code in [
            ({"workspace": "private"}, 404), ({"workspace": "../shop"}, 404),
            ({"workspace": "project"}, 404), ({"subject_id": "missing"}, 404),
            ({"snapshot_id": "unknown"}, 422), ({"requested_at": "2026-12-06"}, 422),
            ({"snapshot_id": "x", "evaluation_version": "unsupported"}, 409),
            ({"snapshot_id": "missing", "evaluation_version": "retail-returns-v1"}, 410),
        ]:
            with self.subTest(changes=changes):
                params = {**SHOP, **changes}
                self.assertEqual(self.web.get(CHECK, params=params).status_code, code)
                self.assertTrue(self.call(params)["isError"])
        self.assertEqual(self.web.get(CHECK, params={**SHOP, "db": "/tmp/x"}).status_code, 422)
        self.assertEqual(self.web.get(CHECK, params=[*SHOP.items(), ("workspace", "shop")]).status_code, 422)

"""Real rule proposals on temporary SQLite files. Never touch an operator's CLI home."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

from p2o import cli
from p2o.workspace import Workspace
from workspace_runtime_api import router


SAMPLES = Path(__file__).resolve().parents[2] / "sample-data"
REVIEWS = "/api/runtime/reviews"
HEADERS = {"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-origin", "X-P2O-Review": "1"}
CHECK = ["check", "return-eligibility", "--workspace", "shop", "--line", "LINE-A",
         "--at", "2026-12-06T12:00:00Z"]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "P2O_HOME": str(self.home), "P2O_SHARED_WORKSPACES": "shop,project",
            "P2O_WORKSPACE_REVIEWS": "1", "P2O_WEB_URL": "http://127.0.0.1:5173",
        }))
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8765"))
        self.base = self.call("package", "install", SAMPLES / "retail-returns", "--workspace", "shop")
        self.call("package", "approve", "--workspace", "shop", "--revision", self.base["revision"])
        self.rules = self.home / "decision-rules.json"

    def call(self, *args, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cli.main([*map(str, args), "--json"])
        self.assertEqual(status, code, err.getvalue())
        return json.loads((err if code else out).getvalue())

    def propose(self, days=21, workspace="shop"):
        source = SAMPLES / "rule-examples/retail-returns.json"
        self.rules.write_text(source.read_text().replace('"value": 14', '"value": ' + str(days)))
        return self.call("package", "propose", self.home, "--workspace", workspace)

    def decide(self, report, status=200, headers=HEADERS, decision="approved", reason="Checked evidence"):
        response = self.client.post(REVIEWS, headers=headers, json={
            "workspace": report["workspace"], "review_id": report["review_id"],
            "decision": decision, "reason": reason,
        })
        self.assertEqual(response.status_code, status, response.text)

    def inspect(self, name="shop"):
        response = self.client.get(REVIEWS, params={"workspace": name})
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_review_does_not_apply_and_cli_uses_exact_reviewed_rules(self):
        original = self.call(*CHECK)
        report = self.propose()
        self.assertEqual(report["tests"]["asserted"], 5)
        self.assertEqual(len(report["cases"]), 5)
        apply = ("package", "apply", "--workspace", "shop", "--review", report["review_id"])
        self.call(*apply, code=3)
        self.decide(report)
        self.decide(report, 409)
        self.assertEqual(self.call(*CHECK), original)
        self.assertEqual(self.inspect()["reviews"][0]["status"], "approved")
        self.assertEqual(self.call(*CHECK, "--approved"), original)
        self.rules.write_text("changed on disk")
        with patch.object(Workspace, "activate", side_effect=ValueError("simulate interrupted activation")):
            self.call(*apply, code=3)
        self.assertEqual(self.inspect()["active"], report["base"])
        self.assertEqual(self.inspect()["reviews"][0]["status"], "approved")
        self.assertEqual(self.call(*apply)["revision"], report["candidate"])
        self.assertEqual(self.inspect()["reviews"][0]["status"], "applied")
        self.assertEqual(self.call(*CHECK)["decisions"][0]["rule_evaluation"]["results"][0]["require"]["value"], 21)
        self.call(*apply, code=3)
        self.assertEqual(self.call(*CHECK, "--snapshot-id", self.base["snapshot_id"],
                                   "--evaluation-version", self.base["evaluation_version"]), original)

    def test_no_review_without_assertions_or_with_a_regression(self):
        failure = self.propose(14)
        self.assertEqual(failure["tests"]["failures"][0]["question_id"], "RET-Q01")
        self.assertEqual(failure["cases"][0]["after"], "ineligible")
        self.decide(failure, 409)
        self.decide(failure, decision="rejected")
        self.call("package", "apply", "--workspace", "shop", "--review", failure["review_id"], code=3)
        for path in (SAMPLES / "retail-returns").iterdir():
            if path.suffix == ".csv" or path.name in {"p2o.json", "policies.json"}:
                (self.home / path.name).write_bytes(path.read_bytes())
        self.rules.unlink()
        installed = self.call("package", "replace", self.home, "--workspace", "shop")
        self.call("package", "approve", "--workspace", "shop", "--revision", installed["revision"])
        untested = self.propose()
        self.assertEqual(untested["tests"]["status"], "validation_only")
        self.decide(untested, 409)

    def test_revision_comparison_is_pinned_and_scoped(self):
        review = self.propose()
        self.decide(review)
        self.call("package", "apply", "--workspace", "shop", "--review", review["review_id"])
        params = {"workspace": "shop", "revision": review["base"], "active": review["candidate"]}
        url = "/api/runtime/comparison"
        response = self.client.get(url, params=params)
        self.assertEqual(response.status_code, 200)
        diff = response.json()
        self.assertEqual(diff["previous"]["policies"][1]["return_window_days"], 14)
        self.assertIsNone(diff["previous"]["rules"])
        self.assertEqual(diff["current"]["rules"]["rules"][0]["require"]["value"], 21)
        self.assertEqual(self.client.get(url, params={**params, "workspace": "private"}).status_code, 404)
        self.call("package", "rollback", "--workspace", "shop", "--revision", review["base"])
        self.assertEqual(self.client.get(url, params=params).status_code, 409)

    def test_rollback_never_restores_permission_to_apply(self):
        first = self.propose()
        second = self.propose(25)
        self.decide(first)
        self.decide(second)
        self.call("package", "apply", "--workspace", "shop", "--review", first["review_id"])
        self.call("package", "rollback", "--workspace", "shop", "--revision", self.base["revision"])
        data = self.inspect()
        self.assertEqual(data["active"], first["base"])
        self.assertEqual(data["reviews"][0]["status"], "stale")
        self.assertEqual([event["kind"] for event in data["activations"]], ["rollback", "apply", "install"])
        self.call("package", "apply", "--workspace", "shop", "--review", second["review_id"], code=3)

    def test_read_only_defaults_and_workspace_isolation(self):
        other = self.call("package", "install", SAMPLES / "release-readiness", "--workspace", "project")
        report = self.propose()
        db = Workspace("shop").path
        before = db.read_bytes()
        self.assertEqual(self.inspect("project")["active"], other["revision"])
        self.decide({**report, "workspace": "project"}, 409)
        with patch.dict(os.environ, {"P2O_WORKSPACE_REVIEWS": ""}):
            self.assertEqual(self.client.get(REVIEWS + "?workspace=shop").status_code, 403)
            self.assertEqual(self.client.get("/api/runtime/comparison", params={
                "workspace": "shop", "revision": "a"*64, "active": "b"*64}).status_code, 403)
            self.decide(report, 403)
        with patch.dict(os.environ, {"P2O_SHARED_WORKSPACES": "project"}):
            self.decide(report, 404)
            self.assertEqual(self.client.get(REVIEWS + "?workspace=shop").status_code, 404)
        self.decide(report, 422, reason="   ")
        self.decide(report, 403, headers={})
        self.decide(report, 403, headers={**HEADERS, "Origin": "https://example.org"})
        self.decide(report, 403, headers={**HEADERS, "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(before, db.read_bytes())

    def test_release_review_uses_captured_commit_and_original_expectations(self):
        source = SAMPLES / "release-readiness"
        project = self.call("package", "install", source, "--workspace", "project")
        self.call("package", "approve", "--workspace", "project", "--revision", project["revision"])
        self.rules.write_text(json.dumps({"format": "p2o.rules.v1", "rules": [
            {"id": "minimum_checks", "require": {"field": "required_check_count", "op": "gte", "value": 4}}
        ]}))
        report = self.call("package", "propose", self.home, "--workspace", "project")
        self.assertEqual(report["cases"][0]["before_reason"], "version_already_released")
        self.decide(report)
        applied = self.call("package", "apply", "--workspace", "project", "--review", report["review_id"])
        self.assertEqual(applied["commit"], report["cases"][0]["subject"])
        self.assertEqual(applied["approved_revision"], report["candidate"])
        self.assertEqual(self.inspect("project")["approved_revision"], report["candidate"])

    def test_browser_handoff_verifies_pins_and_preserves_output(self):
        original = self.call(*CHECK)
        with patch("p2o.browser.HTTPConnection") as connection, patch("p2o.browser.webbrowser.open") as browser:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({**original, "web_path": "https://example.org"})
            self.assertEqual(self.call(*CHECK, "--open"), original)
            url = urlsplit(browser.call_args.args[0])
            self.assertEqual((url.netloc, url.path), ("127.0.0.1:5173", "/workspace/check"))
            query = parse_qs(url.query)
            self.assertEqual(query["snapshot_id"], [self.base["snapshot_id"]])
            self.assertEqual(query["evaluation_version"], [self.base["evaluation_version"]])
            self.assertEqual(query["subject_id"], ["LINE-A"])
            response.read.return_value = "{}"
            self.call(*CHECK, "--open", code=3)
            response.status = 302
            self.call(*CHECK, "--open", code=3)
            self.call(*CHECK, "--line", "LINE-B", "--open", code=2)
            with patch.dict(os.environ, {"P2O_WEB_URL": "https://example.org"}):
                self.call(*CHECK, "--open", code=2)
            browser.assert_called_once()

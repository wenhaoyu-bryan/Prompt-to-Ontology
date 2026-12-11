"""Verify the rule coverage and policy preview without changing active decisions."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

from retail_returns import api, policy_review
from retail_returns.service import RetailReturnsService


FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
PREFIX = "/api/retail-returns"
REQUESTED_AT = "2026-12-06T12:00:00Z"


class RetailPolicyReviewTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.sources = root / "sources"
        self.database = root / "runtime" / "dataset.sqlite3"
        self.service = RetailReturnsService(FIXTURE, self.database)
        self.enterContext(patch.object(api, "service", self.service))
        app = FastAPI()
        app.include_router(api.router)
        app.include_router(policy_review.router)
        self.client = self.enterContext(TestClient(app))

    def eligibility(self, line):
        response = self.client.get(f"{PREFIX}/eligibility", params={
            "order_line_id": line,
            "requested_at": REQUESTED_AT,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def db_state(self):
        with closing(sqlite3.connect(self.database)) as connection:
            return (
                connection.execute("SELECT snapshot_id FROM active_snapshot").fetchall(),
                connection.execute("SELECT count(*) FROM snapshots").fetchone(),
            )

    def test_rules_link_to_the_real_bundled_acceptance_questions(self):
        response = self.client.get(f"{PREFIX}/rule-coverage")
        self.assertEqual(response.status_code, 200, response.text)
        coverage = response.json()
        self.assertEqual(coverage["requirements_version"], "retail-returns-requirements-v1")
        actual_links = {rule["id"]: [question["id"] for question in rule["questions"]] for rule in coverage["rules"]}
        self.assertEqual(actual_links, {
            "RET-R01": ["RET-Q01", "RET-Q02"],
            "RET-R02": ["RET-Q01", "RET-Q02", "RET-Q03", "RET-Q04"],
            "RET-R03": ["RET-Q03"],
            "RET-R04": ["RET-Q04"],
        })
        expected_questions = json.loads((FIXTURE / "questions.json").read_text())["questions"]
        expected_questions = {question["id"]: question for question in expected_questions}
        for rule in coverage["rules"]:
            self.assertTrue(rule["title_en"] and rule["title_zh"] and rule["rationale_en"] and rule["rationale_zh"])
            for source in rule["sources"]:
                self.assertTrue((FIXTURE / source["file"]).is_file())
            for question in rule["questions"]:
                self.assertEqual(question, expected_questions[question["id"]])
        self.assertFalse(self.database.exists())

    def test_requirement_distinguishes_an_unbound_field_from_missing_delivery_evidence(self):
        shutil.copytree(FIXTURE, self.sources)
        manifest = self.sources / "bindings.json"
        original = manifest.read_text()
        bindings = json.loads(original)
        del bindings["delivery_time"]
        manifest.write_text(json.dumps(bindings))
        self.service.import_dataset(self.sources)

        coverage_url = f"{PREFIX}/requirement-coverage"
        db_before = self.db_state()
        response = self.client.get(coverage_url)
        self.assertEqual(response.status_code, 200, response.text)
        broken = response.json()
        self.assertEqual(broken["status"], "not_covered")
        checks = {check["id"]: check for check in broken["checks"]}
        self.assertEqual(checks["delivery_relationship"]["status"], "covered")
        time_check = checks["delivery_time"]
        self.assertEqual(time_check["status"], "missing")
        self.assertEqual(time_check["message_zh"], "签收时间未绑定")
        self.assertEqual(broken["acceptance"]["status"], "blocked")
        self.assertIsNone(broken["acceptance"]["actual_status"])

        blocked_requests = [
            ("eligibility", {"order_line_id": "LINE-C", "requested_at": REQUESTED_AT}),
            ("comparison", {}),
            ("policy-impact", {"policy_id": "RET-02", "return_window_days": 21}),
        ]
        for route, params in blocked_requests:
            with self.subTest(route=route):
                response = self.client.get(f"{PREFIX}/{route}", params=params)
                self.assertEqual(response.status_code, 424, response.text)
                detail = response.json()["detail"]
                self.assertEqual(detail["code"], "requirement_not_covered")
                self.assertEqual(detail["requirement_id"], "RET-R02")
                self.assertEqual(detail["issues"], [
                    {key: time_check[key] for key in ("id", "code", "message_en", "message_zh")}
                ])
        self.assertEqual(self.db_state(), db_before)

        manifest.write_text(original)
        self.service.import_dataset(self.sources)

        response = self.client.get(coverage_url)
        self.assertEqual(response.status_code, 200, response.text)
        restored = response.json()
        self.assertNotEqual(restored["snapshot_id"], broken["snapshot_id"])
        self.assertEqual(restored["status"], "covered")
        self.assertEqual(
            [check["status"] for check in restored["checks"]],
            ["covered", "covered"],
        )
        acceptance = restored["acceptance"]
        self.assertEqual(
            (acceptance["question_id"], acceptance["order_line_id"], acceptance["status"]),
            ("RET-Q03", "LINE-C", "passed"),
        )
        self.assertEqual((acceptance["actual_status"], acceptance["reason_code"]), ("unknown", "missing_delivery"))
        self.assertEqual(acceptance["web_path"], self.eligibility("LINE-C")["web_path"])

        historic = self.client.get(coverage_url, params={
            "snapshot_id": broken["snapshot_id"], "evaluation_version": broken["evaluation_version"],
        })
        self.assertEqual(historic.status_code, 200, historic.text)
        self.assertEqual(historic.json(), broken)

    def test_requirement_checks_that_the_linked_acceptance_question_exists(self):
        shutil.copytree(FIXTURE, self.sources)
        bank = self.sources / "questions.json"
        data = json.loads(bank.read_text())
        data["questions"] = [question for question in data["questions"] if question["id"] != "RET-Q03"]
        bank.write_text(json.dumps(data))

        with patch.object(policy_review, "BUNDLED_REVIEW_DIR", self.sources):
            response = self.client.get(f"{PREFIX}/requirement-coverage")
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["status"], "not_covered")
        self.assertTrue(all(check["status"] == "covered" for check in report["checks"]))
        self.assertEqual(report["acceptance"]["status"], "missing")

    def test_preview_changes_the_draft_result_without_writing_a_snapshot(self):
        baseline_b = self.eligibility("LINE-B")
        baseline_c = self.eligibility("LINE-C")
        db_before = self.db_state()
        response = self.client.get(f"{PREFIX}/policy-impact", params={
            "policy_id": "RET-02",
            "return_window_days": 21,
            "snapshot_id": baseline_b["snapshot_id"],
            "evaluation_version": baseline_b["evaluation_version"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["requirements_version"], "retail-returns-requirements-v1")
        for field in ("snapshot_id", "mapping_version", "evaluation_version"):
            self.assertEqual(result[field], baseline_b[field])
        self.assertEqual((result["current_return_window_days"], result["draft_return_window_days"]), (14, 21))
        self.assertEqual(result["unavailable"], [])
        cases = {case["order_line_id"]: case for case in result["cases"]}
        self.assertEqual(set(cases), {"LINE-A", "LINE-B", "LINE-C", "LINE-D1", "LINE-D2"})
        self.assertEqual(cases["LINE-A"]["before"], cases["LINE-A"]["after"])
        self.assertEqual(cases["LINE-D2"]["after"]["reason_code"], "final_sale")
        b = cases["LINE-B"]
        self.assertEqual(b["question_id"], "RET-Q02")
        self.assertEqual((b["before"]["status"], b["after"]["status"]), ("ineligible", "eligible"))
        self.assertEqual((b["before"]["deadline_at"], b["after"]["deadline_at"]), (
            "2026-11-30T12:00:00Z", "2026-12-07T12:00:00Z",
        ))
        self.assertEqual(b["before"]["evidence"], baseline_b["evidence"])
        self.assertEqual(b["before"]["evidence"], b["after"]["evidence"])
        self.assertNotIn("web_path", b["after"])
        for decision in (cases["LINE-C"]["before"], cases["LINE-C"]["after"]):
            self.assertEqual((decision["status"], decision["reason_code"]), ("unknown", "missing_delivery"))
            self.assertEqual(decision["missing_evidence"], ["delivery_event"])
            self.assertIsNone(decision["deadline_at"])

        pinned_path = f"{PREFIX}/eligibility?{urlsplit(baseline_b['web_path']).query}"
        self.assertEqual(self.client.get(pinned_path).json(), baseline_b)
        self.assertEqual(self.eligibility("LINE-B"), baseline_b)
        self.assertEqual(self.eligibility("LINE-C"), baseline_c)
        self.assertEqual(self.db_state(), db_before)

    def test_preview_reports_linked_cases_missing_from_the_snapshot(self):
        shutil.copytree(FIXTURE, self.sources)
        for filename in ("order_lines.csv", "fulfillment_events.csv"):
            source_file = self.sources / filename
            rows = source_file.read_text().splitlines()
            source_file.write_text("\n".join(row for row in rows if "LINE-C" not in row) + "\n")
        self.service.import_dataset(self.sources)

        response = self.client.get(f"{PREFIX}/policy-impact", params={"policy_id": "RET-02", "return_window_days": 21})
        self.assertEqual(response.status_code, 200, response.text)
        impact = response.json()
        self.assertEqual(impact["unavailable"], [{
            "question_id": "RET-Q03", "order_line_id": "LINE-C", "reason": "missing_order_line",
        }])
        self.assertNotIn("LINE-C", {case["order_line_id"] for case in impact["cases"]})

    def test_comparison_includes_policy_versions_outside_the_two_demo_orders(self):
        shutil.copytree(FIXTURE, self.sources)
        manifest = self.sources / "policies.json"
        policies = json.loads(manifest.read_text())
        policies["versions"].append({
            "policy_id": "RET-03",
            "effective_from": "2026-11-20T00:00:00Z",
            "return_window_days": 3,
            "final_sale_excluded": True,
        })
        manifest.write_text(json.dumps(policies))
        self.service.import_dataset(self.sources)

        response = self.client.get(f"{PREFIX}/comparison")
        self.assertEqual(response.status_code, 200, response.text)
        comparison = response.json()
        self.assertEqual([case["policy"]["policy_id"] for case in comparison["cases"]], ["RET-01", "RET-02"])
        self.assertEqual([policy["policy_id"] for policy in comparison["policies"]], ["RET-01", "RET-02", "RET-03"])
        preview = self.client.get(f"{PREFIX}/policy-impact", params={
            "policy_id": "RET-03", "return_window_days": 14,
            "snapshot_id": comparison["snapshot_id"], "evaluation_version": comparison["evaluation_version"],
        })
        self.assertEqual(preview.status_code, 200, preview.text)
        line_d1 = next(case for case in preview.json()["cases"] if case["order_line_id"] == "LINE-D1")
        self.assertEqual((line_d1["before"]["status"], line_d1["after"]["status"]), ("ineligible", "eligible"))

    def test_standalone_fixture_check_rejects_unbound_delivery_time(self):
        shutil.copytree(FIXTURE, self.sources)
        script = self.sources / "verify.py"
        bindings_path = self.sources / "bindings.json"
        valid = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        bindings = json.loads(bindings_path.read_text())
        del bindings["delivery_time"]
        bindings_path.write_text(json.dumps(bindings))

        invalid = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
        self.assertNotEqual(invalid.returncode, 0, invalid.stdout)
        self.assertIn("delivery_time_unbound", invalid.stderr)

    def test_preview_checks_policy_and_snapshot_against_the_requested_version(self):
        baseline = self.eligibility("LINE-B")
        base = {"policy_id": "RET-02", "return_window_days": 21}
        variations = [
            ({"policy_id": "RET-MISSING"}, 404),
            ({"return_window_days": -1}, 422),
            ({"return_window_days": 9999999999}, 422),
            ({"snapshot_id": baseline["snapshot_id"]}, 422),
            ({"snapshot_id": baseline["snapshot_id"], "evaluation_version": "unsupported"}, 409),
            ({"snapshot_id": "missing-snapshot", "evaluation_version": baseline["evaluation_version"]}, 410),
        ]
        for override, expected in variations:
            with self.subTest(override=override):
                response = self.client.get(f"{PREFIX}/policy-impact", params={**base, **override})
                self.assertEqual(response.status_code, expected, response.text)

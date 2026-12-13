"""Exercise all five Rule Studio routes through the application."""

import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from main import app


BASE = "/api/rule-studio"


class RuleStudioApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.driver = self.enterContext(patch("rule_studio.service.get_driver"))

    def test_catalog_and_detail_use_schema_without_graph_access(self):
        catalog = self.client.get(f"{BASE}/rules")
        self.assertEqual(catalog.status_code, 200)
        rule = next(r for r in catalog.json()["rules"] if r["id"] == "RR001")
        detail = self.client.get(f"{BASE}/rules/RR001")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["rule"], rule)
        self.assertIn("logic_explanation", detail.json())
        self.assertEqual(self.client.get(f"{BASE}/rules/missing").status_code, 404)
        self.driver.assert_not_called()

    def test_simulation_is_read_only_and_distinguishes_missing_data(self):
        for properties, status in [({"fat_100g": 22}, "triggered"), ({"fat_100g": 10}, "passed"), ({}, "not_evaluable")]:
            with self.subTest(status=status):
                body = {"rule_id": "RR001", "properties": properties}
                response = self.client.post(f"{BASE}/simulate", json=body)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], status)
                self.assertEqual(response.json()["would_generate_evidence"], status == "triggered")
        self.driver.assert_not_called()

    def test_simulation_validation_preserves_http_errors(self):
        url = f"{BASE}/simulate"
        for body in ({}, {"rule_id": "missing"}, {"rule_id": "RR001", "ingredients_complete": "false"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(url, json=body).status_code, 400)
        self.assertEqual(self.client.post(url).status_code, 422)

    def test_coverage_and_product_results_agree_on_graph_fixture(self):
        product = {"id": "P1", "name": "Sample", "fat_100g": 22}
        result = Mock()
        result.single.return_value = {"p": product}
        session = self.driver.return_value.session.return_value.__enter__.return_value
        session.run.side_effect = [
            [{"id": "P1", "name": product["name"], "p": product}], [],
            result, [], [{"rule_id": "RR001", "severity": "high", "evidence": "fat_100g"}],
        ]
        summary = self.client.get(f"{BASE}/evaluation-summary")
        detail = self.client.get(f"{BASE}/products/P1/rules")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(summary.json()["summary"]["total_products"], 1)
        self.assertEqual(detail.json()["product_id"], "P1")
        statuses = {r["rule_id"]: r["status"] for r in summary.json()["by_product"][0]["results"]}
        results = detail.json()["results"]
        self.assertEqual({r["rule_id"]: r["status"] for r in results}, statuses)
        self.assertEqual(statuses["RR001"], "triggered")
        self.assertTrue(next(r for r in results if r["rule_id"] == "RR001")["in_graph"])

    def test_graph_failures_retain_endpoint_specific_errors(self):
        self.driver.side_effect = RuntimeError("offline")
        for path, message in [
            ("evaluation-summary", "Failed to evaluate rules"),
            ("products/P1/rules", "Failed to get product rules"),
        ]:
            with self.subTest(path=path):
                response = self.client.get(f"{BASE}/{path}")
                self.assertEqual(response.status_code, 500)
                self.assertEqual(response.json()["detail"], f"{message}: offline")

"""Exercise the read-only demo against imported data, without Neo4j."""

from datetime import timedelta
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from retail_returns import api
from retail_returns.service import RetailReturnsService, evaluate


FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
URL = "/api/retail-returns/comparison"


class RetailReturnsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.sources = root / "source"
        self.sources.mkdir()
        for name in ("orders.csv", "order_lines.csv", "fulfillment_events.csv", "policies.json", "questions.json"):
            shutil.copyfile(FIXTURE / name, self.sources / name)
        self.snapshot = root / "runtime" / "dataset.json"
        self.service = RetailReturnsService(self.sources, self.snapshot)
        patcher = patch.object(api, "service", self.service)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def comparison(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_compares_actual_lines_and_preserves_source_evidence(self):
        self.assertFalse(self.snapshot.exists())
        comparison = self.comparison()
        self.assertTrue(self.snapshot.exists())
        first, second = comparison["cases"]
        self.assertEqual(comparison["store"], "Northline Home")
        self.assertEqual(comparison["requested_at"], "2026-12-06T12:00:00Z")
        self.assertEqual(first["sku"], second["sku"])
        self.assertEqual(first["delivered_at"], second["delivered_at"])
        self.assertEqual([item["order_id"] for item in (first, second)], ["ORD-A", "ORD-B"])
        self.assertEqual([item["status"] for item in (first, second)], ["eligible", "ineligible"])
        self.assertEqual(first["reason_code"], "within_window")
        self.assertEqual(second["reason_code"], "outside_window")
        self.assertEqual(first["deadline_at"], "2026-12-16T12:00:00Z")
        self.assertEqual(second["deadline_at"], "2026-11-30T12:00:00Z")
        self.assertEqual(first["policy"]["policy_id"], "RET-01")
        self.assertEqual(second["policy"]["policy_id"], "RET-02")
        self.assertEqual(second["evidence"], {
            "order": {"file": "orders.csv", "record_id": "ORD-B"},
            "order_line": {"file": "order_lines.csv", "record_id": "LINE-B"},
            "delivery": {"file": "fulfillment_events.csv", "record_id": "EV-B-DEL"},
            "policy": {"file": "policies.json", "record_id": "RET-02"},
        })
        shutil.rmtree(self.sources)
        self.assertEqual(self.comparison(), comparison)

    def test_reimport_recalculates_from_changed_order_and_policy_records(self):
        original = self.comparison()
        policy_file = self.sources / "policies.json"
        policies = json.loads(policy_file.read_text())
        policies["versions"][1]["return_window_days"] = 21
        policy_file.write_text(json.dumps(policies))
        order_file = self.sources / "orders.csv"
        order_file.write_text(
            order_file.read_text().replace("ORD-A,2026-11-01T09:00:00Z", "ORD-A,2026-11-08T00:00:00Z")
        )
        self.assertEqual(self.comparison(), original)
        self.service.import_dataset(self.sources)
        first, second = self.comparison()["cases"]
        self.assertEqual(first["policy"]["policy_id"], "RET-02")
        self.assertEqual(first["policy"]["effective_from"], first["ordered_at"])
        self.assertEqual(second["status"], "eligible")
        self.assertEqual(second["deadline_at"], "2026-12-07T12:00:00Z")

    def test_evaluation_honors_exact_deadline_and_missing_or_final_sale_evidence(self):
        dataset = self.service.load()
        requested_at = dataset.comparison[0].requested_at
        short_window = evaluate(dataset, "LINE-B", requested_at)
        deadline = short_window.deadline_at
        self.assertEqual(evaluate(dataset, "LINE-B", deadline).status, "eligible")
        self.assertEqual(evaluate(dataset, "LINE-B", deadline + timedelta(microseconds=1)).status, "ineligible")
        missing = evaluate(dataset, "LINE-C", requested_at)
        self.assertEqual((missing.status, missing.reason_code), ("unknown", "missing_delivery"))
        self.assertIsNone(missing.deadline_at)
        self.assertIsNone(missing.evidence.delivery)
        self.assertEqual(evaluate(dataset, "LINE-D1", requested_at).status, "eligible")
        self.assertEqual(evaluate(dataset, "LINE-D2", requested_at).reason_code, "final_sale")

    def test_invalid_import_leaves_the_existing_runtime_snapshot_intact(self):
        original = self.comparison()
        order_lines = self.sources / "order_lines.csv"
        order_lines.write_text(order_lines.read_text().replace("LINE-A,ORD-A", "LINE-A,ORD-ABSENT"))
        with self.assertRaisesRegex(ValueError, "Unknown order ORD-ABSENT"):
            self.service.import_dataset(self.sources)
        self.assertEqual(self.comparison(), original)

    def test_import_rejects_a_comparison_without_an_order_line(self):
        questions_file = self.sources / "questions.json"
        questions = json.loads(questions_file.read_text())
        questions["questions"][0]["order_line_ids"] = []
        questions_file.write_text(json.dumps(questions))
        with self.assertRaisesRegex(ValueError, "order_line_ids"):
            self.service.import_dataset(self.sources)
        self.assertFalse(self.snapshot.exists())

    def test_import_rejects_shipment_after_known_delivery(self):
        events = self.sources / "fulfillment_events.csv"
        events.write_text(events.read_text().replace(
            "EV-A-SHIP,LINE-A,shipped,2026-11-14T08:00:00Z",
            "EV-A-SHIP,LINE-A,shipped,2026-11-17T08:00:00Z",
        ))
        with self.assertRaisesRegex(ValueError, "Shipment EV-A-SHIP occurs after delivery"):
            self.service.import_dataset(self.sources)
        self.assertFalse(self.snapshot.exists())

"""The legacy demo APIs must never write by default."""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from graph_snapshot import restore_snapshot
from main import app


class DemoWriteBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_direct_write_routes_are_closed_by_default(self):
        requests = [
            ("/api/action", {"action_name": "adjust_stock", "params": {}}),
            ("/api/dataset/clear", {"dataset": "all"}),
            ("/api/pipeline/batch-import", {"tables": []}),
            ("/api/demo/reset", {}),
            ("/api/demo/seed", {}),
            ("/api/demo/clear", {}),
            ("/api/graph/snapshots/example/restore", {}),
            ("/api/pet-food/import-sample", {}),
        ]
        with patch.dict(os.environ, {"ENABLE_LEGACY_DEMO_WRITES": "false"}):
            for path, body in requests:
                with self.subTest(path=path):
                    response = self.client.post(path, json=body)
                    self.assertEqual(response.status_code, 403, response.text)

            for path in ("/api/data/import/PetFoodProduct", "/api/data/import/nodes", "/api/data/import/edges"):
                with self.subTest(path=path):
                    response = self.client.post(path, files={"file": ("sample.csv", "id\nPF1\n", "text/csv")})
                    self.assertEqual(response.status_code, 403, response.text)

    def test_explicit_opt_in_reaches_existing_validation(self):
        with patch.dict(os.environ, {"ENABLE_LEGACY_DEMO_WRITES": "true"}):
            response = self.client.post("/api/dataset/clear", json={})
        self.assertEqual(response.status_code, 400)


class SnapshotRestoreTests(unittest.TestCase):
    url = "/api/graph/snapshots/example/restore"

    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.enterContext(patch.dict(os.environ, {
            "ENABLE_LEGACY_DEMO_WRITES": "true", "SNAPSHOT_RESTORE_ENABLED": "true",
        }))
        self.restore = self.enterContext(patch("main.gs_restore_snapshot"))

    def test_restore_requires_both_switches(self):
        for flag in ("ENABLE_LEGACY_DEMO_WRITES", "SNAPSHOT_RESTORE_ENABLED"):
            with self.subTest(flag=flag), patch.dict(os.environ, {flag: "false"}):
                response = self.client.post(self.url, json={"confirm": True})
                self.assertEqual(response.status_code, 403)
        self.restore.assert_not_called()

    def test_restore_accepts_only_json_true(self):
        for value in (False, None, "false", "true", 1, [True], {"value": True}):
            with self.subTest(confirm=value):
                response = self.client.post(self.url, json={"confirm": value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["detail"], "confirm=true is required for restore")
        self.assertEqual(self.client.post(self.url, json={}).status_code, 400)
        self.restore.assert_not_called()

        self.restore.return_value.model_dump.return_value = {"status": "restored"}
        response = self.client.post(self.url, json={"confirm": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "restored"})
        self.restore.assert_called_once_with("example", confirm=True)

    def test_direct_service_rejects_truthy_non_booleans_before_reading_a_snapshot(self):
        with patch("graph_snapshot.service.get_snapshot", return_value=None) as lookup:
            for value in ("false", "true", 1):
                with self.subTest(confirm=value), self.assertRaisesRegex(ValueError, "confirm=True"):
                    restore_snapshot("example", confirm=value)
            lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main()

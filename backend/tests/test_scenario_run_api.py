"""Exercise the scenario lifecycle without running any demo actions."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from scenario_run import storage


BASE = "/api/scenario-runs"


class ScenarioRunApiTests(TestCase):
    def setUp(self):
        runtime = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(storage, "RUNTIME_DIR", runtime))
        self.enterContext(patch.object(storage, "RUNS_FILE", runtime / "scenario_runs.json"))
        self.client = TestClient(app, follow_redirects=False)
        self.addCleanup(self.client.close)

    def test_scenarios_is_a_catalog_and_demo_health_remains_available(self):
        catalog = self.client.get(f"{BASE}/scenarios")
        self.assertEqual(catalog.status_code, 200)
        self.assertIn("golden_demo_pet_food", [s["scenario_id"] for s in catalog.json()["scenarios"]])
        with patch("main.get_demo_health", return_value={"graph_ready": True}):
            self.assertEqual(self.client.get("/api/demo/health").json(), {"graph_ready": True})

    def test_progress_and_artifacts_survive_reopening_the_run(self):
        created = self.client.post(BASE, json={"scenario_id": "golden_demo_pet_food"})
        self.assertEqual(created.status_code, 200)
        run = created.json()
        url = f"{BASE}/{run['run_id']}"
        first, second, third = [step["step_id"] for step in run["steps"][:3]]
        self.assertEqual(run["current_step_id"], first)

        started = self.client.post(f"{url}/steps/{first}/start")
        self.assertEqual(started.json()["status"], "running")
        completed = self.client.post(f"{url}/steps/{first}/complete", json={"result_summary": "Checked"})
        self.assertEqual(completed.json()["current_step_id"], second)
        skipped = self.client.post(f"{url}/steps/{second}/skip")
        self.assertEqual(skipped.json()["current_step_id"], third)
        attached = self.client.post(f"{url}/attach-artifact", json={
            "artifact_type": "snapshot_id", "artifact_id": "snap-test",
        })
        self.assertEqual(attached.status_code, 200)

        saved = storage.load_runs()[0]
        self.assertEqual(saved.steps[0].result_summary, "Checked")
        self.assertEqual(saved.steps[1].status, "skipped")
        self.assertEqual(saved.artifacts.snapshot_id, "snap-test")
        self.assertEqual(self.client.get(url).json(), attached.json())
        finished = self.client.post(f"{url}/complete")
        self.assertEqual(finished.json()["status"], "completed")
        self.assertEqual(self.client.get(BASE).json()["runs"], [finished.json()])

    def test_invalid_requests_keep_status_codes_and_create_no_runs(self):
        for body in ({}, {"scenario_id": "missing"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(BASE, json=body).status_code, 400)
        self.assertEqual(self.client.get(f"{BASE}/missing").status_code, 404)
        self.assertEqual(self.client.post(f"{BASE}/missing/steps/fake/start").status_code, 400)
        self.assertEqual(self.client.post(f"{BASE}/missing/attach-artifact", json={}).status_code, 400)
        self.assertEqual(self.client.get(BASE).json(), {"runs": []})

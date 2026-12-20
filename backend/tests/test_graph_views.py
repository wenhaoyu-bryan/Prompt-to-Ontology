"""Graph browsing reads installed data, never the sample files or unapproved candidates."""

import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

from main import app
from p2o.ontology.model import Schema, Changes
from p2o.ontology.store import Ontology
from release_readiness.package import ReleaseWorkspace
from retail_returns.package import ReturnsWorkspace


SAMPLE = Path(__file__).resolve().parents[2] / "sample-data"
GRAPH = "/api/runtime/graph"
REQUEST = dict(workspace="store", capability="return-eligibility", subject_id="LINE-A",
               requested_at="2026-12-10T12:00:00Z")


class GraphViewsTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "P2O_HOME": str(self.home), "P2O_SHARED_WORKSPACES": "store,build",
            "P2O_GRAPH_ONTOLOGIES": "pilot", "P2O_GRAPH_SOURCE_ROOTS": "{}",
        }))
        self.client = TestClient(app, base_url="http://127.0.0.1:8765")
        self.addCleanup(self.client.close)
        self.store = ReturnsWorkspace("store")
        self.base = self.store.publish(SAMPLE / "retail-returns", install=True)

    def read(self, params, status=200):
        response = self.client.get(GRAPH, params=params)
        self.assertEqual(response.status_code, status, response.text[:200])
        if status == 200:
            self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_history_and_trace_match_the_same_approved_check(self):
        self.read(REQUEST, 409)
        self.store.approve(self.base["revision"])
        copy = self.home / "replacement"
        shutil.copytree(SAMPLE / "retail-returns", copy)
        definition = json.loads((SAMPLE / "rule-examples/retail-returns.json").read_text())
        definition["rules"][0]["require"]["value"] = 21
        (copy / "decision-rules.json").write_text(json.dumps(definition))
        revised = self.store.publish(copy, install=False)
        self.assertEqual(self.read(REQUEST)["snapshots"], [self.base["snapshot_id"]])
        pin = dict(REQUEST, snapshot_id=revised["snapshot_id"], evaluation_version=revised["evaluation_version"])
        self.read(pin, 410)
        self.store.approve(revised["revision"])
        before = self.store.workspace.path.read_bytes()
        current = self.read(REQUEST)
        self.assertEqual(current["snapshots"], [revised["snapshot_id"], self.base["snapshot_id"]])
        old = self.read(dict(pin, snapshot_id=self.base["snapshot_id"]))
        self.assertEqual(old["decision"]["result"]["status"], "eligible")
        self.assertIsNone(old["decision"]["result"]["web_path"])
        skipped = self.read(dict(REQUEST, subject_id="LINE-D2"))["decision"]["checks"][-1]
        self.assertEqual(skipped["outcome"], "skipped")
        self.assertEqual(skipped["refs"], ["OrderLine:LINE-D2"])
        trace = current["decision"]
        self.assertEqual(trace["result"]["status"], "ineligible")
        self.assertEqual(trace["result"], self.client.get("/api/runtime/check", params=pin).json()["decisions"][0])
        self.assertEqual(set(trace["cited"]), set(old["decision"]["cited"]))
        self.assertEqual(trace["checks"][-1]["id"], "rule:lamp_limit")
        self.assertEqual(trace["checks"][-1]["outcome"], "failed")
        self.assertEqual(trace["checks"][-1]["facts"]["elapsed_days"], 24)
        self.assertIn("FulfillmentEvent:EV-A-SHIP", {r["target"] for r in current["links"]})
        self.assertNotIn("FulfillmentEvent:EV-A-SHIP", trace["cited"])
        self.assertEqual(before, self.store.workspace.path.read_bytes())

    def test_scope_and_invalid_pins_do_not_fall_back(self):
        self.store.approve(self.base["revision"])
        self.read(dict(REQUEST, snapshot_id=self.base["snapshot_id"]), 422)
        self.read(dict(REQUEST, snapshot_id=self.base["snapshot_id"], evaluation_version="wrong"), 409)
        self.read(dict(REQUEST, workspace="elsewhere"), 404)
        self.read(dict(REQUEST, ontology="retail-returns"), 422)
        self.read(dict(REQUEST, capability="release-readiness"), 422)
        self.read(dict(REQUEST, subject_id="missing"), 404)
        self.read(dict(REQUEST, requested_at="bad"), 422)
        self.read([("workspace", "store"), ("workspace", "pilot")], 422)
        for url in [GRAPH, GRAPH + "-ontologies"]:
            self.assertEqual(self.client.get(url, headers={"Origin": "https://example.org"}).status_code, 403)
        data = self.read(dict(workspace="store"))
        self.assertIsNone(data["decision"])
        self.assertTrue(any(t.get("derived") for t in data["schema"]["link_types"]))
        trace = self.read(dict(REQUEST, subject_id="LINE-C"))["decision"]
        self.assertEqual(trace["result"]["status"], "unknown")
        self.assertIn("delivery_event", trace["result"]["missing_evidence"])
        self.assertEqual(trace["checks"][-1]["refs"], [])
        self.assertEqual(trace["checks"][-1]["outcome"], "unknown")

    def test_release_evidence_uses_its_own_model_and_evaluator(self):
        release = ReleaseWorkspace("build")
        meta = release.publish(SAMPLE / "release-readiness", install=True)
        release.approve(meta["revision"])
        query = dict(workspace="build", capability="release-readiness",
                     subject_id="a0f4aa7d964f4c8195c251311f4697fe2756782e", requested_at="2026-12-14T06:00:00Z")
        data = self.read(query)
        trace = data["decision"]
        self.assertEqual(trace["result"], self.client.get("/api/runtime/check", params=query).json()["decisions"][0])
        self.assertEqual({t["name"] for t in data["schema"]["object_types"]}, {"GitCommit", "Job", "Run", "Policy"})
        self.assertEqual({row["id"] for row in trace["checks"] if row["outcome"] == "failed"}, {"unused_version"})
        self.assertLessEqual(set(trace["cited"]), {n["id"] for n in data["nodes"]})

    def test_typed_ontology_provenance_is_opt_in_and_digest_bound(self):
        root = self.home / "data"
        shutil.copytree(SAMPLE / "project-records", root)
        ontology = Ontology("pilot")
        ontology.create(Schema.model_validate_json((root / "schema.json").read_bytes()))
        def rows(filename):
            return [json.loads(line) for line in (root / filename).read_text().splitlines()]
        relations = rows("relations.jsonl")
        relations[0]["evidence"][0]["locator"] = "L4-L5"
        ontology.apply(Changes(facts=rows("facts.jsonl"), relations=relations), source_root=root)
        query = dict(workspace="pilot")
        os.environ["P2O_SHARED_WORKSPACES"] = ""
        self.assertEqual(self.client.get(GRAPH + "-ontologies").json(), {"ontologies": ["pilot"]})
        data = self.read(query)
        self.assertNotIn("decision", data)
        self.assertEqual((len(data["nodes"]), len(data["links"])), (6, 4))
        self.assertNotIn("excerpt", data["links"][0]["evidence"][0])
        self.read(dict(REQUEST, workspace="pilot"), 422)
        os.environ["P2O_GRAPH_SOURCE_ROOTS"] = json.dumps({"pilot": str(root)})
        pin = dict(query, snapshot_id=data["snapshot_id"])
        def source():
            return next(r for r in self.read(pin)["links"] if r["record_id"] == "R1")["evidence"][0]
        self.assertIn("owns", source()["excerpt"])
        brief = root / "brief.md"
        lines = brief.read_text().splitlines()
        self.assertEqual(source()["excerpt"], "\n".join(lines[3:5]))
        lines[4] = "Changed only the second line of the citation."
        brief.write_text("\n".join(lines))
        self.assertFalse(source()["verified"])
        self.assertNotIn("excerpt", source())
        brief.unlink()
        self.assertFalse(source()["verified"])
        self.assertNotIn("excerpt", source())
        (root / "brief.md").write_text("changed\n" * 12)
        self.assertFalse(source()["verified"])
        self.assertNotIn("excerpt", source())
        os.environ["P2O_GRAPH_ONTOLOGIES"] = ""
        self.read(pin, 404)

"""The browser compares only snapshots explicitly exposed by a local CLI workspace."""

from datetime import datetime
import json
import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

from main import app
from p2o.ontology.model import Changes, Schema
from p2o.ontology.store import Ontology


SAMPLE = Path(__file__).resolve().parents[2] / "sample-data/project-records"
URL = "/api/runtime/ontology-overview"


class OverviewTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "P2O_HOME": str(self.home), "P2O_SHARED_WORKSPACES": "",
            "P2O_GRAPH_ONTOLOGIES": "pilot", "P2O_GRAPH_SOURCE_ROOTS": "{}",
        }))
        self.client = TestClient(app, base_url="http://127.0.0.1:8765")
        self.addCleanup(self.client.close)
        self.ontology = Ontology("pilot")
        self.initial = self.ontology.create(Schema.model_validate_json((SAMPLE / "schema.json").read_text()))

    def install_records(self):
        def rows(filename):
            return [json.loads(line) for line in (SAMPLE / filename).read_text().splitlines()]
        return self.ontology.apply(Changes(facts=rows("facts.jsonl"), relations=rows("relations.jsonl"),
                                           **json.loads((SAMPLE / "decisions.json").read_text())), source_root=SAMPLE)

    def read(self, **params):
        response = self.client.get(URL, params={"workspace": "pilot", **params})
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn(str(self.home), response.text)
        self.assertNotIn(str(SAMPLE), response.text)
        return response.json()

    def test_history_preserves_rollbacks_and_matches_cli_decision_impact(self):
        base = self.install_records()
        after = self.ontology.apply(Changes.model_validate_json((SAMPLE / "missing-review.json").read_text()),
                                    expected=base["revision"])
        self.ontology.rollback(base["revision"], expected=after["revision"])
        original = self.ontology.ws.path.read_bytes()
        report = self.read(snapshot_id=after["snapshot_id"], compare_to=base["snapshot_id"], filter="changed")
        self.assertEqual(report["active_snapshot"], base["snapshot_id"])
        self.assertEqual(report["snapshot_id"], after["snapshot_id"])
        self.assertEqual([item["kind"] for item in report["history"]], ["rollback", "apply", "apply", "install"])
        self.assertEqual(report["history"][0]["previous_snapshot_id"], after["snapshot_id"])
        self.assertEqual([item["relations"] for item in report["history"]], [4, 3, 4, 0])
        self.assertEqual(report["definitions"][0]["name"], "delivery-ready")
        removed = report["delta"]["relations"]
        self.assertEqual(removed["removed"], 1)
        self.assertEqual(removed["items"][0]["id"], "R4")
        self.assertIn({"name": "evidence", "before": "brief.md · L7", "after": None}, removed["items"][0]["fields"])
        impact = report["impact"]
        expected = self.ontology.impact(None, at=datetime.fromisoformat(impact["requested_at"]),
                                        snapshot_id=base["snapshot_id"], compare_to=after["snapshot_id"])
        for field in ("summary", "items", "base_snapshot_id", "snapshot_id", "matched", "next_offset"):
            self.assertEqual(impact[field], expected[field])
        self.assertEqual(impact["items"][0]["change"], "status_changed")
        self.assertEqual(impact["items"][0]["after"]["status"], "unknown")
        self.assertIsNone(self.read()["delta"])
        self.assertEqual(self.ontology.ws.path.read_bytes(), original)

    def test_rule_references_follow_observed_paths_on_each_snapshot(self):
        base = self.install_records()
        self.ontology.apply(Changes.model_validate_json((SAMPLE / "rejected.json").read_text()),
                            expected=base["revision"], source_root=SAMPLE)
        for report, expected in [(self.read(), False), (self.read(snapshot_id=base["snapshot_id"]), True)]:
            inputs = report["impact"]["items"][0]["inputs"]
            self.assertEqual(inputs["rules"]["acceptance"], ["accepted"])
            field = inputs["fields"]["accepted"]
            self.assertEqual(field["property"], "approved")
            path = field["paths"][0]
            self.assertEqual(path["record"], {"type": "Acceptance", "id": "A1"})
            self.assertIs(path["value"], expected)
            self.assertEqual(path["links"][-1]["id"], "R4")
            self.assertNotIn("citations", json.dumps(inputs))

    def test_source_digests_are_opt_in_and_do_not_return_raw_lines(self):
        self.install_records()
        self.assertEqual(self.read()["validation"]["unverified"], 10)
        root = self.home / "copy"
        copytree(SAMPLE, root)
        os.environ["P2O_GRAPH_SOURCE_ROOTS"] = json.dumps({"pilot": str(root)})
        report = self.read()
        self.assertEqual(report["validation"]["verified"], 10)
        self.assertEqual(report["sources"][0]["source"], "brief.md")
        self.assertNotIn("attended the kickoff", json.dumps(report))
        brief = root / "brief.md"
        brief.write_text("private replacement text\n" * 10)
        stale = self.read()
        self.assertEqual(stale["validation"]["stale"], 10)
        self.assertNotIn("private replacement", json.dumps(stale))
        brief.unlink()
        self.assertEqual(self.read()["sources"][0]["unverified"], 10)

    def test_bounded_structural_differences_without_decisions(self):
        rows = [dict(type="Person", id=str(i), properties={"name": "Long" * 100}) for i in range(51)]
        rows[0]["evidence"] = [dict(source=str(self.home / "private.txt"), locator="L1")]
        applied = self.ontology.apply(Changes(facts=rows))
        report = self.read(compare_to=self.initial["snapshot_id"])
        graph = self.client.get("/api/runtime/graph", params={"workspace": "pilot"})
        self.assertEqual(graph.status_code, 200)
        self.assertNotIn(str(self.home), graph.text)
        self.assertEqual(report["validation"]["uncited"], 50)
        self.assertEqual(report["impact"]["summary"]["total"], 0)
        facts = report["delta"]["facts"]
        self.assertTrue(facts["truncated"])
        self.assertEqual((facts["added"], len(facts["items"])), (51, 50))
        self.assertLessEqual(max(len(field["after"]) for field in facts["items"][0]["fields"]), 256)
        self.ontology.apply(Changes(facts=[dict(type="Person", id="1", properties={"name": "Changed"})]),
                            expected=applied["revision"])
        edit = self.read(compare_to=applied["snapshot_id"])["delta"]["facts"]["items"][0]
        self.assertEqual(edit["fields"][0]["name"], "properties.name")
        self.assertEqual(edit["fields"][0]["after"], "Changed")

    def test_schema_and_rule_edits_with_paginated_impact(self):
        base = self.install_records()
        schema = json.loads((SAMPLE / "schema.json").read_text())
        schema["object_types"][0]["properties"].append({"name": "budget", "type": "number"})
        schema["link_types"][0]["cardinality"] = "ONE_TO_ONE"
        decisions = json.loads((SAMPLE / "decisions.json").read_text())
        decisions["decisions"][0]["policy"]["rules"][0]["require"]["value"] = False
        self.ontology.apply(Changes(schema=schema,
                                    facts=[dict(type="Project", id="P2", properties={"name": "Second"})],
                                    **decisions), expected=base["revision"])
        first = self.read(compare_to=base["snapshot_id"], limit=1)
        for group, field in (("object_types", "properties.budget"), ("link_types", "cardinality"),
                             ("decisions", "rules.has_owner")):
            self.assertEqual(first["delta"][group]["updated"], 1)
            self.assertEqual(first["delta"][group]["items"][0]["fields"][0]["name"], field)
        impact = first["impact"]
        self.assertEqual((impact["matched"], len(impact["items"]), impact["next_offset"]), (2, 1, 1))
        self.assertEqual(impact["items"][0]["subject_id"], "P1")
        more = self.read(compare_to=base["snapshot_id"], limit=1, offset=impact["next_offset"])["impact"]
        self.assertIsNone(more["next_offset"])
        self.assertEqual(more["items"][0]["subject_id"], "P2")
        self.assertEqual(more["summary"], impact["summary"])

    def test_failed_evaluation_preserves_the_structural_diff(self):
        self.install_records()
        with patch("graph_views.overview.compare", side_effect=ValueError("Traversal exceeds limit")):
            report = self.read(compare_to=self.initial["snapshot_id"])
        self.assertIsNone(report["impact"])
        self.assertEqual(report["impact_error"], "evaluation_unavailable")
        self.assertEqual(report["delta"]["relations"]["added"], 4)

    def test_no_fallback_to_another_workspace_or_active_snapshot(self):
        for params, status in (({"workspace": "private"}, 404), ({"compare_to": "missing"}, 410),
                               ({"snapshot_id": "missing"}, 410), ({"filter": "bad"}, 422), ({"limit": 101}, 422),
                               ({"source_root": "no"}, 422), ({"workspace": ["pilot", "pilot"]}, 422)):
            response = self.client.get(URL, params={"workspace": "pilot", **params})
            self.assertEqual(response.status_code, status)
        self.assertEqual(self.client.get(URL, headers={"Origin": "https://example.org"}).status_code, 403)
        os.environ["P2O_SHARED_WORKSPACES"] = "pilot"
        self.assertEqual(self.client.get(URL, params={"workspace": "pilot"}).status_code, 404)

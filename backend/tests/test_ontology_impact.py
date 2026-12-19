"""Agent-facing impact reports over isolated SQLite ontologies."""

from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o.cli import main
from p2o.workspace import Workspace


DEMO = Path(__file__).resolve().parents[2] / "sample-data" / "project-records"
AT = "2026-03-20T00:00:00Z"


def policy():
    return json.loads((DEMO / "decisions.json").read_text())["decisions"][0]


def simple(name, subject, binding, expected):
    return dict(name=name, subject_type=subject, bindings={"value": binding},
                policy={"format": "p2o.rules.v1", "rules": [
                    {"id": "test", "require": {"field": "value", "op": "eq", "value": expected}}]})


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, P2O_HOME=self.enterContext(TemporaryDirectory())))
        self.call("ontology", "create", "pilot", "--schema", DEMO / "schema.json")
        for kind in ("facts", "relations"):
            self.bare = self.call(kind, "import", DEMO / f"{kind}.jsonl", "--source-root", DEMO)
        self.base = self.call("ontology", "apply", DEMO / "decisions.json")
        self.db = Workspace("pilot").path

    def call(self, *args, data=None, error=None, workspace="pilot"):
        args = list(map(str, args))
        if args[:2] != ["ontology", "create"]:
            args.extend(["--workspace", workspace])
        out, err = StringIO(), StringIO()
        with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(out), redirect_stderr(err):
            status = main([*args, "--json"])
        if error:
            self.assertNotEqual(status, 0)
            self.assertFalse(out.getvalue())
            self.assertEqual(json.loads(err.getvalue())["error"]["code"], error, err.getvalue())
            return
        self.assertEqual(status, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())

    def impact(self, *args, **kw):
        return self.call("ontology", "impact", *args, "--at", AT, **kw)

    def test_automatic_reverse_dependency_with_exact_gap_and_no_writes(self):
        original = self.db.read_bytes()
        report = self.impact(DEMO / "missing-review.json", "--details")
        self.assertEqual(report["schema_version"], "p2o.impact.v1")
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["base_revision"], self.base["revision"])
        self.assertEqual(report["summary"]["status_changed"], 1)
        self.assertEqual(report["summary"]["gaps_added"], 1)
        row, = report["items"]
        self.assertEqual((row["decision"], row["subject_type"], row["subject_id"]), ("delivery-ready", "Project", "P1"))
        self.assertEqual((row["before"]["status"], row["after"]["status"]), ("passed", "unknown"))
        self.assertEqual(row["changed_rules"], ["acceptance"])
        self.assertEqual(row["changed_fields"], ["accepted"])
        self.assertEqual(row["edited_records"], [
            {"kind": "relations", "type": "REVIEWS", "id": "R4", "change": "removed"}])
        gap, = row["after"]["gaps"]
        self.assertEqual((gap["direction"], gap["at"], gap["reason"]),
                         ("in", {"type": "Release", "id": "V1"}, "missing_link:REVIEWS"))
        self.assertEqual([r["id"] for r in gap["links"]], ["R2", "R3"])
        self.assertEqual(row["before"]["evidence"]["relations"][-1]["citations"][0]["locator"], "L7")
        self.impact("--snapshot-id", report["snapshot_id"], error="snapshot_unavailable")
        self.assertEqual(self.db.read_bytes(), original)

    def test_object_change_can_reach_multiple_subjects_without_affecting_unrelated_records(self):
        self.call("ontology", "apply", "-", data={
            "facts": [{"type": "Deliverable", "id": "D2", "properties": {"title": "Other report"}}],
            "relations": [{"type": "HAS_RELEASE", "id": "R5", "source_id": "D2", "target_id": "V1",
                           "evidence": [{"source": "test", "locator": "1"}]}],
            "decisions": [
                simple("delivered", "Deliverable", {"path": [{"link": "HAS_RELEASE"},
                       {"link": "REVIEWS", "direction": "in"}], "property": "approved"}, True),
                simple("named", "Person", {"property": "name"}, "Alex Chen")],
        })
        approval = self.call("facts", "get", "--type", "Acceptance", "--id", "A1")["items"][0]
        approval["properties"]["approved"] = False
        report = self.impact("-", data={"facts": [approval]})
        self.assertEqual(report["summary"]["status_changed"], 3)
        self.assertEqual(report["summary"]["unchanged"], 2)
        self.assertEqual([r["subject_id"] for r in report["items"]], ["D1", "D2", "P1"])
        for item in report["items"]:
            self.assertEqual(item["after"]["status"], "failed")
            self.assertEqual(item["edited_records"][0]["id"], "A1")
            self.assertEqual(item["after"]["gaps"], [])
        approval["properties"].update(approved=True, on="2026-03-20")
        self.assertFalse(self.impact("-", data={"facts": [approval]})["items"])
        approval["evidence"] = [{"source": "corrected", "locator": "L3"}]
        self.assertEqual(self.impact("-", data={"facts": [approval]})["summary"]["basis_changed"], 3)

    def test_same_verdict_different_paths_and_distinct_policy_only_edit(self):
        edge = self.call("relations", "get", "--type", "OWNED_BY", "--id", "R1")["items"][0]
        edge["target_id"] = "U2"
        report = self.impact("-", data={"relations": [edge]})
        self.assertEqual(report["items"][0]["change"], "basis_changed")
        self.assertEqual(report["items"][0]["changed_fields"], ["owner"])
        d = policy()
        d["policy"]["rules"][0]["require"].update(op="ne", value=False)
        report = self.impact("-", data={"decisions": [d]})
        self.assertEqual(report["summary"]["policy_only"], 1)
        self.assertEqual(report["decisions"][0]["definition"]["changed_rules"], ["has_owner"])
        self.assertEqual(report["items"][0]["changed_rules"], [])
        d["policy"]["rules"][0]["require"]["value"] = True
        result = self.impact("-", "--filter", "status", data={"decisions": [d]})
        self.assertEqual(result["items"][0]["after"]["status"], "failed")

    def test_addition_removal_and_retargeted_subject_type_do_not_fake_status_transitions(self):
        self.call("ontology", "apply", "-", data={"facts": [
            {"type": "Person", "id": "P1", "properties": {"name": "Different person"}}]})
        d = simple("delivery-ready", "Person", {"property": "name"}, "Someone")
        report = self.impact("-", data={"decisions": [d]})
        self.assertEqual([report["summary"][s] for s in ("added", "removed", "status_changed")], [3, 1, 0])
        self.assertIsNone(report["items"][-1]["after"])
        self.assertIsNone(report["items"][0]["before"])
        report = self.impact("-", data={"remove_decisions": [d["name"]]})
        self.assertEqual(report["decisions"][0]["definition"]["change"], "removed")
        self.assertEqual(report["summary"]["removed"], 1)
        bare = self.impact("--snapshot-id", self.bare["snapshot_id"])
        self.assertEqual((bare["summary"]["total"], bare["decisions"]), (0, []))

    def test_audit_missing_properties_ambiguity_unavailable_rule_and_uncited_input(self):
        skipped = simple("skipped", "Project", {"property": "name"}, "Unreachable")
        skipped["policy"]["rules"][0]["when"] = {"field": "value", "op": "eq", "value": "No"}
        self.call("ontology", "apply", "-", data={
            "facts": [{"type": "Person", "id": "U3", "properties": {"name": "Test"}}],
            "decisions": [simple("uncited", "Person", {"property": "name"}, "Test"),
                          simple("owned", "Project", {"path": [{"link": "OWNED_BY"}],
                                 "edge_property": "since"}, "2026-03-01"), skipped]})
        query = self.call("explore", "overview")
        argv = next(a for a in query["next_commands"] if a[1:3] == ["ontology", "impact"])
        audit = self.call(*[part for part in argv[1:-1] if not part.startswith("--workspace=")])
        self.assertEqual(audit["mode"], "audit")
        self.assertEqual(audit["summary"]["unchanged"], 6)
        self.assertEqual(audit["matched"], 2)
        self.assertEqual([i["after"]["gaps"][0]["reason"] for i in audit["items"]],
                         ["no_applicable_rules", "uncited_property:Person.name"])
        self.assertEqual(audit["items"][1]["after"]["status"], "passed")
        r = self.call("relations", "get", "--type", "OWNED_BY", "--id", "R1")["items"][0]
        r["properties"] = {}
        row, = self.impact("-", data={"relations": [r]})["items"]
        self.assertEqual(row["after"]["gaps"][0]["at"], {"type": "OWNED_BY", "id": "R1"})
        self.assertEqual(row["after"]["gaps"][0]["reason"], "missing_property:OWNED_BY.since")
        schema = self.call("schema", "show")["schema"]
        schema["link_types"][0]["cardinality"] = "MANY_TO_MANY"
        r.update(id="R5", target_id="U3", properties={"since": "2026-03-02"})
        rows = self.impact("-", "--filter", "status", data={"schema": schema, "relations": [r]})["items"]
        self.assertEqual(rows[0]["after"]["gaps"][0]["reason"], "ambiguous_binding")

    def test_gap_is_visible_under_decisive_failure(self):
        d = policy()
        d["policy"]["rules"][0]["require"]["value"] = False
        changes = json.loads((DEMO / "missing-review.json").read_text())
        changes["decisions"] = [d]
        item, = self.impact("-", "--filter", "gaps", data=changes)["items"]
        self.assertEqual(item["after"]["status"], "failed")
        self.assertEqual(item["after"]["gaps"][0]["rule_ids"], ["acceptance"])

    def test_new_gap_filter_separates_existing_missing_evidence_from_the_proposal(self):
        self.call("ontology", "apply", DEMO / "missing-review.json", "--expect-revision", self.base["revision"])
        d = policy()
        d["policy"]["rules"][-1]["id"] = "reviewed"
        rename = {"decisions": [d]}
        self.assertEqual(self.impact("-", "--filter", "new-gaps", data=rename)["matched"], 0)
        proposal = {**rename, "remove_relations": [{"type": "OWNED_BY", "id": "R1"}]}
        report = self.impact("-", "--filter", "new-gaps", data=proposal)
        row, = report["items"]
        self.assertEqual(row["change"], "basis_changed")
        self.assertEqual(report["summary"]["gaps_added"], 1)
        self.assertEqual(report["summary"]["gaps_removed"], 0)
        self.assertEqual({g["field"]: g["state"] for g in row["after"]["gaps"]},
                         {"owner": "new", "accepted": "retained"})
        previous = self.impact("--compare-to", self.base["snapshot_id"])
        self.assertEqual(previous["items"][0]["before"]["gaps"][0]["state"], "removed")

    def test_pins_match_apply_replay_and_gap_recovery(self):
        change = DEMO / "missing-review.json"
        preview = self.impact(change, "--details")
        actual = self.call("ontology", "apply", change, "--expect-revision", preview["base_revision"],
                           "--expect-snapshot", preview["snapshot_id"])
        self.assertEqual(preview["snapshot_id"], actual["snapshot_id"])
        old = preview["base_snapshot_id"]
        self.impact(change, "--expect-revision", preview["base_revision"], error="workspace_error")
        historic = self.impact("--snapshot-id", old, "--compare-to", actual["snapshot_id"], "--details")
        self.assertEqual((historic["summary"], historic["items"]), (preview["summary"], preview["items"]))
        self.assertEqual(self.impact("--compare-to", old)["summary"]["gaps_removed"], 1)
        self.assertEqual(self.impact("--snapshot-id", old)["matched"], 0)
        self.assertEqual(self.impact()["matched"], 1)
        self.assertEqual(self.call("ontology", "show")["snapshot_id"], actual["snapshot_id"])

    def test_paginated_results_across_batches_and_empty_subjects(self):
        d = simple("participant", "Person", {"property": "name"}, "Test")
        facts = [{"type": "Person", "id": f"T{i:03}", "properties": {"name": "Test"}} for i in range(66)]
        changes = dict(decisions=[d], facts=facts)
        first = self.impact("-", "--limit", 50, data=changes)
        last = self.impact("-", "--offset", first["next_offset"], "--expect-snapshot", first["snapshot_id"],
                           data=changes)
        self.assertEqual(first["summary"], last["summary"])
        self.assertEqual(first["matched"], 68)
        self.assertIsNone(last["next_offset"])
        ids = [item["subject_id"] for item in first["items"] + last["items"]]
        self.assertEqual(ids, sorted({f["id"] for f in facts} | {"U1", "U2"}))
        self.call("ontology", "create", "empty", "--schema", DEMO / "schema.json")
        empty = self.impact("-", data={"decisions": [d]}, workspace="empty")
        self.assertEqual(empty["decisions"][0]["summary"]["total"], 0)
        self.assertEqual(empty["decisions"][0]["definition"]["change"], "added")

    def test_malformed_input_missing_pin_and_corruption_never_return_partial_results(self):
        before = self.db.read_bytes()
        for args in [("--compare-to", "missing", DEMO / "rejected.json"), ("--limit", 0), ("--offset", -1),
                     ("--source-root", DEMO), ("--filter", "invalid"), ("--snapshot-id", "x", "--snapshot-id", "x")]:
            self.impact(*args, error="invalid_request")
        self.impact(DEMO / "rejected.json", "--expect-snapshot", "wrong", error="workspace_error")
        self.call("ontology", "create", "other")
        self.impact("--compare-to", self.base["snapshot_id"], workspace="other", error="snapshot_unavailable")
        self.impact("-", data={"remove_facts": [{"type": "Acceptance", "id": "A1"}]}, error="invalid_data")
        with patch("p2o.ontology.evaluation.MAX_PATHS", 0):
            self.impact(error="invalid_data")
        self.assertEqual(self.db.read_bytes(), before)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM ontology_relations WHERE id='R4'")
        self.impact(error="workspace_error")

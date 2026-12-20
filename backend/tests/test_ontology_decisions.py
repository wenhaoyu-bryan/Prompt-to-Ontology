"""Decision authoring, evidence and replay through the installed CLI contract."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o.cli import main
from p2o.workspace import Workspace


DEMO = Path(__file__).resolve().parents[2] / "sample-data" / "project-records"
AT = "2026-03-20T00:00:00Z"
DECISION = json.loads((DEMO / "decisions.json").read_bytes())["decisions"][0]
CHECK = ("check", "ontology", "--decision", "delivery-ready", "--id", "P1", "--at", AT)
PREVIEW = ("--dry-run", "--decision", "delivery-ready", "--id", "P1", "--at", AT)


def compare(name, value, op="eq"):
    return {"field": name, "op": op, "value": value}


def proposal(bindings, require, **options):
    rule = {"id": "test", "require": require, **options}
    return dict(name="delivery-ready", subject_type="Project", bindings=bindings,
                policy=dict(format="p2o.rules.v1", rules=[rule]))


class OntologyDecisionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, P2O_HOME=self.enterContext(TemporaryDirectory())))
        self.call("ontology", "create", "pilot", "--schema", DEMO / "schema.json")
        for kind in ("facts", "relations"):
            self.original = self.call(kind, "import", DEMO / f"{kind}.jsonl", "--source-root", DEMO)
        self.initial = self.call("ontology", "apply", DEMO / "decisions.json")

    def call(self, *args, data=None, fail=None, workspace="pilot"):
        args = list(map(str, args))
        if args[:2] not in (["ontology", "create"], ["ontology", "describe"]):
            args.extend(["--workspace", workspace])
        stdout, stderr = StringIO(), StringIO()
        with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([*args, "--json"])
        if fail:
            self.assertNotEqual(code, 0)
            self.assertFalse(stdout.getvalue())
            self.assertIn(fail, stderr.getvalue())
            return json.loads(stderr.getvalue())["error"]
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertFalse(stderr.getvalue())
        return json.loads(stdout.getvalue())

    def check(self, *options):
        return self.call(*CHECK, *options)["decisions"][0]

    def preview(self, change):
        return self.call("ontology", "apply", "-", *PREVIEW, data=change)["decision_preview"]["after"]["decisions"][0]

    def test_shared_envelope_explicit_forward_and_reverse_links_and_citations(self):
        spec = self.call("ontology", "describe")
        self.assertIn("decisions", spec["properties"])
        self.assertIn("gte", spec["x-rule-syntax"]["operators"]["number"])
        self.assertEqual(self.call("schema", "show")["decisions"], [DECISION])
        envelope = self.call(*CHECK)
        self.assertEqual(envelope["schema_version"], "p2o.check.v1")
        self.assertEqual(envelope["subject_type"], "Project")
        row = envelope["decisions"][0]
        self.assertEqual((row["subject_id"], row["decision"], row["status"]), ("P1", "delivery-ready", "passed"))
        self.assertEqual(row["snapshot_id"], self.initial["snapshot_id"])
        self.assertEqual(row["rule_evaluation"]["format"], "p2o.rules.v1")
        evidence = row["evidence"]
        self.assertEqual({r["id"] for r in evidence["objects"]}, {"U1", "P1", "D1", "V1", "A1"})
        self.assertEqual([e["id"] for e in evidence["relations"]], ["R1", "R2", "R3", "R4"])
        self.assertEqual(evidence["relations"][-1]["citations"][0]["locator"], "L7")
        self.assertEqual(len(evidence["relations"][-1]["citations"][0]["sha256"]), 64)
        approved = evidence["bindings"]["accepted"]["paths"][0]
        self.assertEqual(approved["endpoint"], {"type": "Acceptance", "id": "A1"})
        self.assertIs(approved["value"], True)
        self.assertNotIn("Alex Chen", json.dumps(evidence))

    def test_two_previews_never_mutate_and_guarded_write_matches_preview(self):
        db = Workspace("pilot").path
        baseline = db.read_bytes()
        initial = self.check()
        missing = self.call("ontology", "apply", DEMO / "missing-review.json", *PREVIEW)
        after = missing["decision_preview"]["after"]["decisions"][0]
        self.assertEqual(after["status"], "unknown")
        self.assertEqual(after["missing_evidence"], ["accepted"])
        path = after["evidence"]["bindings"]["accepted"]["paths"][0]
        self.assertEqual((path["endpoint"]["id"], path["gap"]), ("V1", "missing_link:REVIEWS"))
        change = ("ontology", "apply", DEMO / "rejected.json", "--source-root", DEMO)
        trial = self.call(*change, *PREVIEW)
        self.assertEqual(trial["decision_preview"]["before"]["decisions"], [initial])
        rejected = trial["decision_preview"]["after"]["decisions"][0]
        self.assertEqual((rejected["status"], rejected["failed_requirements"]), ("failed", ["rule:acceptance"]))
        self.assertEqual(db.read_bytes(), baseline)
        self.call(*change, "--decision", "delivery-ready", "--id", "P1", fail="invalid_request")
        self.call(*change, "--expect-revision", trial["base_revision"], "--expect-snapshot", trial["snapshot_id"])
        self.assertEqual(self.check(), rejected)
        self.assertEqual(self.check("--snapshot-id", initial["snapshot_id"], "--evaluation-version",
                                    initial["evaluation_version"]), initial)
        self.assertEqual(self.call("validate", "--source-root", DEMO)["sources"]["pinned"], 10)

    def test_decision_only_change_replay_export_delete_and_rollback(self):
        old = self.check()
        modified = deepcopy(DECISION)
        modified["policy"]["rules"][0]["require"]["value"] = False
        change = {"decisions": [modified]}
        self.call("ontology", "apply", "-", data=change, fail="--expect-revision")
        changed = self.call("ontology", "apply", "-", "--expect-revision", self.initial["revision"], data=change)
        self.assertEqual(changed["changes"]["decisions"]["updated"], ["delivery-ready"])
        self.assertNotEqual(changed["snapshot_id"], old["snapshot_id"])
        self.assertFalse(self.call("ontology", "apply", "-", data=change)["changed"])
        current = self.check()
        self.assertEqual(current["status"], "failed")
        self.assertNotEqual(current["rule_evaluation"]["sha256"], old["rule_evaluation"]["sha256"])
        self.assertEqual(self.check("--snapshot-id", old["snapshot_id"], "--evaluation-version",
                                    old["evaluation_version"]), old)
        exported = self.call("ontology", "export")
        self.call("ontology", "create", "mirror")
        self.call("ontology", "apply", "-", workspace="mirror", data=exported)
        self.assertEqual(self.call(*CHECK, workspace="mirror")["decisions"][0], current)
        self.call(*CHECK, "--snapshot-id", old["snapshot_id"], "--evaluation-version",
                  old["evaluation_version"], workspace="mirror", fail="snapshot_unavailable")
        removed = self.call("ontology", "apply", "-", "--expect-revision", changed["revision"],
                            data={"remove_decisions": ["delivery-ready"]})
        self.assertEqual(removed["snapshot_id"], self.original["snapshot_id"])
        self.call(*CHECK, fail="Unknown decision")
        self.call("ontology", "rollback", "--revision", self.initial["revision"],
                  "--expect-revision", removed["revision"])
        self.assertEqual(self.check(), old)

    def test_rebinding_the_same_rules_changes_only_snapshot_identity_and_evidence(self):
        current = self.check()
        delta = deepcopy(DECISION)
        delta["bindings"]["owner"]["path"][0]["link"] = "DELIVERS"
        trial = self.preview({"decisions": [delta]})
        self.assertNotEqual(current["snapshot_id"], trial["snapshot_id"])
        self.assertEqual(current["rule_evaluation"]["sha256"], trial["rule_evaluation"]["sha256"])
        self.assertEqual(trial["evidence"]["bindings"]["owner"]["paths"][0]["endpoint"]["id"], "D1")

    def test_incomplete_branches_ambiguity_and_decisive_negatives(self):
        change = {
            "facts": [{"type": "Release", "id": "V2", "properties": {"version": "0.3.0"}}],
            "relations": [{"type": "HAS_RELEASE", "id": "R5", "source_id": "D1", "target_id": "V2",
                           "evidence": [{"source": "release.csv", "locator": "row 2"}]}],
        }
        trial = self.preview(change)
        self.assertEqual(trial["status"], "unknown")
        paths = trial["evidence"]["bindings"]["accepted"]["paths"]
        self.assertEqual({p["endpoint"]["id"] for p in paths}, {"A1", "V2"})
        flexible = deepcopy(DECISION)
        flexible["bindings"]["accepted"]["select"] = "any"
        self.assertEqual(self.preview(dict(change, decisions=[flexible]))["status"], "passed")
        flexible["bindings"]["accepted"]["select"] = "one"
        ambiguous = self.preview(dict(change, decisions=[flexible]))
        self.assertEqual(ambiguous["status"], "unknown")
        self.assertTrue(ambiguous["evidence"]["bindings"]["accepted"]["ambiguous"])
        change["facts"].extend(json.loads((DEMO / "rejected.json").read_bytes())["facts"])
        change["remove_relations"] = [{"type": "OWNED_BY", "id": "R1"}]
        denied = self.preview(change)
        self.assertEqual((denied["status"], denied["reason_code"]), ("failed", "rule_failed:acceptance"))
        self.assertEqual(denied["missing_evidence"], ["owner"])

    def test_short_circuit_negation_and_no_applicable_rules(self):
        bindings = {"owner": DECISION["bindings"]["owner"], "project": {"property": "name"}}
        yes = compare("project", "Harbor inventory pilot")
        absent = {"not": compare("owner", True)}
        without = {"remove_relations": [{"type": "OWNED_BY", "id": "R1"}]}
        for expr, expected in [({"any": [yes, absent]}, "passed"), (absent, "unknown")]:
            trial = self.preview(dict(without, decisions=[proposal(bindings, expr)]))
            self.assertEqual(trial["status"], expected)
            if expected == "passed":
                self.assertEqual(list(trial["evidence"]["bindings"]), ["project"])
        skipped = self.preview({"decisions": [proposal(bindings, absent, when={"not": yes})]})
        self.assertEqual((skipped["status"], skipped["reason_code"]), ("unknown", "no_applicable_rules"))
        self.assertEqual(skipped["rule_evaluation"]["results"][0]["outcome"], "skipped")

    def test_schema_is_checked_even_for_skipped_rules_and_absent_records(self):
        edge = {"path": [{"link": "OWNED_BY"}], "edge_property": "since"}
        valid = proposal({"since": edge}, compare("since", "2026-03-01"))
        self.assertEqual(self.preview({"decisions": [valid]})["status"], "passed")
        for binding, literal, reason in [
            ({"property": "typo"}, "X", "Unknown property"),
            ({"path": [{"link": "HAS_RELEASE"}], "select": "exists"}, True, "Cannot follow"),
            ({"path": [{"link": "OWNED_BY", "direction": "in"}], "select": "exists"}, True, "Cannot follow"),
            ({"property": "name", "select": "all"}, True, "boolean"),
            ({"select": "exists"}, True, "nonempty"),
            ({"edge_property": "since"}, "2026-03-01", "nonempty"),
            (edge, "2026-02-30", "date literal"),
            ({"property": "name"}, True, "string"),
            ({"property": "name", "script": "run"}, True, "invalid_data"),
        ]:
            with self.subTest(binding=binding):
                decision = proposal({"x": binding}, compare("x", literal))
                self.call("ontology", "apply", "-", data={"decisions": [decision]}, fail=reason)
        schema = self.call("schema", "show")["schema"]
        # Drop the required property and the only object that used it in the same proposal.
        schema["object_types"][-1]["properties"].pop(0)
        self.call("ontology", "apply", "-", data={
            "schema": schema, "remove_facts": [{"type": "Acceptance", "id": "A1"}],
            "remove_relations": [{"type": "REVIEWS", "id": "R4"}],
        }, fail="Unknown property Acceptance.approved")
        self.assertEqual(self.initial["revision"], self.call("ontology", "show")["revision"])

    def test_new_domain_without_an_adapter_batch_and_omitted_property(self):
        self.call("ontology", "create", "warehouse")
        decision = proposal({"qty": {"property": "stock"}, "state": {"property": "state"}},
                            compare("qty", 5, "gte"), when=compare("state", "active"))
        decision.update(subject_type="Item", name="stock-ok")
        item_type = {"name": "Item", "properties": [
            {"name": "stock", "type": "integer"},
            {"name": "state", "type": "enum", "enum_values": ["active", "retired"]},
        ]}
        change = {"schema": {"object_types": [item_type]}, "decisions": [decision], "facts": [
            {"type": "Item", "id": key, "properties": {"state": "active", **props}}
            for key, props in (("a", {"stock": 5}), ("b", {"stock": 0}), ("c", {}))
        ]}
        result = self.call("ontology", "apply", "-", workspace="warehouse", data=change)
        batch = self.call("check", "ontology", "--decision", "stock-ok", "--id", "a", "--id", "b",
                          "--id", "c", workspace="warehouse")["decisions"]
        self.assertEqual([x["status"] for x in batch], ["passed", "failed", "unknown"])
        self.assertEqual({x["snapshot_id"] for x in batch}, {result["snapshot_id"]})
        self.assertEqual(batch[2]["evidence"]["bindings"]["qty"]["paths"][0]["gap"], "missing_property:Item.stock")
        decision["policy"]["rules"][0]["require"]["value"] = 6
        trial = self.call("ontology", "apply", "-", "--dry-run", "--decision", "stock-ok", "--id", "a",
                          workspace="warehouse", data={"decisions": [decision]})
        self.assertEqual(trial["decision_preview"]["before"]["decisions"][0]["status"], "passed")
        self.assertEqual(trial["decision_preview"]["after"]["decisions"][0]["status"], "failed")
        decision["policy"]["rules"][0]["when"]["value"] = "typo"
        self.call("ontology", "apply", "-", workspace="warehouse", data=change, fail="enum literal")

    def test_unknown_inputs_do_not_fall_back_to_the_active_definition(self):
        self.call(*CHECK, "--id", "missing", fail="subject_not_found")
        self.call(*CHECK, "--snapshot-id", self.initial["snapshot_id"], fail="invalid_request")
        self.call(*CHECK, "--snapshot-id", self.original["snapshot_id"], "--evaluation-version",
                  "ontology-rules-v1", fail="Unknown decision")
        self.call(*CHECK, "--snapshot-id", self.initial["snapshot_id"], "--evaluation-version",
                  "future", fail="evaluator_unavailable")
        self.call("ontology", "apply", "-", data={"decisions": [DECISION]*2}, fail="Duplicate decision")
        self.call("ontology", "apply", "-", data={"decisions": [DECISION], "remove_decisions": ["delivery-ready"]},
                  fail="Duplicate decision")
        self.call("ontology", "apply", "-", data={"remove_decisions": ["not-there"]}, fail="missing decision")
        with patch("p2o.ontology.evaluation.MAX_PATHS", 0):
            self.call(*CHECK, fail="exceeds")

    def test_invalid_conditions_are_blocked_before_switching_workspace_revision(self):
        previous = self.call("ontology", "history")
        for expr, reason in [
            ({"field": "typo", "op": "eq", "value": True}, "unknown field"),
            ({"field": "owner", "op": "gte", "value": True}, "invalid operator"),
            ({"all": [compare("owner", "true")]}, "boolean"),
            ({"any": []}, "conditions"),
            ({"run": "arbitrary"}, "field/op/value"),
        ]:
            spec = proposal(DECISION["bindings"], expr, when=compare("owner", False))
            self.call("ontology", "apply", "-", data={"decisions": [spec]}, fail=reason)
        bad = proposal(DECISION["bindings"], compare("owner", True), when=None)
        self.call("ontology", "apply", "-", data={"decisions": [bad]}, fail="omit when")
        self.assertEqual(previous, self.call("ontology", "history"))

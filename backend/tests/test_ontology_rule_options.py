"""Rule comparison must isolate data from policy changes and preserve the review boundary."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from unittest.mock import patch

from p2o.cli import main
from p2o.ontology import rule_review
from p2o.ontology.store import Ontology
from p2o.workspace import ApprovalRequired, WorkspaceError

if __package__:
    from .test_ontology_repair import AT, RepairFixture, decision, edge, note
else:
    from test_ontology_repair import AT, RepairFixture, decision, edge, note


PATH = [{"link": "CITES"}]


class RuleComparisonTests(RepairFixture):
    def select(self, doc, *args):
        return self.call("repair", "select", "-", *args, data=doc)

    def compare(self, doc, *args, **kwargs):
        return self.call("repair", "compare", "-", *args, data=doc, **kwargs)

    def pending(self, *, nested=False):
        incoming = decision("incoming", {"path": [{"link": "CITES", "direction": "in"}], "select": "exists"})
        one = decision("one", {"path": PATH, "property": "open"})
        if nested:
            one["policy"]["rules"][0]["require"] = {"not": {"field": "v", "op": "eq", "value": False}}
        self.setup_notes(incoming, one, facts=[note(str(i), open=i != 3) for i in range(5)])
        doc = self.raw(edge("a", "0", "1"), edge("b", "0", "2"), edge("c", "0", "3"), edge("d", "0", "4"))
        draft = self.select(doc)
        ids = {i["record"]["id"]: i["item_id"] for i in draft["items"]}
        return self.select(draft, "--accept", ids["a"], "--reject", ids["d"]), ids

    def test_compare_holds_evidence_constant_and_replays_every_rule_edit(self):
        draft, ids = self.pending()
        before = self.database.read_bytes()
        base = self.compare(draft)
        self.assertEqual(base["state"], "no_proposal")
        self.assertEqual(base["evidence_snapshot_id"], draft["impact"]["snapshot_id"])
        report = self.compare(draft, "--all-pending")
        self.assertEqual(report, self.compare(draft, "--item", ids["c"], "--item", ids["b"]))
        self.assertTrue(report["dry_run"])
        self.assertFalse(report["semantics_checked"])
        self.assertEqual(set(report["pending_item_ids"]), {ids["b"], ids["c"]})
        combined = self.select(draft, "--accept", ids["b"], "--accept", ids["c"])
        self.assertEqual(report["evidence_snapshot_id"], combined["impact"]["snapshot_id"])
        self.assertEqual(report["pending_effect"]["summary"]["status_changed"], 3)
        group, = report["groups"]
        self.assertEqual(group["focus_scope"], "new_pending_gaps")
        self.assertEqual(group["example"]["link_citation_checks"], {"verified": 3})
        difference, = group["disagreements"]
        self.assertEqual(group["all_vs_any"]["distinguishing_cases"], 1)
        expected = {"keep": "unknown", "consensus": "unknown", "all_match": "failed", "any_match": "passed"}
        self.assertEqual(difference["verdicts"], expected)
        for option in group["options"]:
            kind = option["kind"]
            self.assertEqual(option["summary"]["total"], 10)
            self.assertEqual(option["summary"]["before"], report["baseline"])
            self.assertEqual(option["focus"][0]["after"], expected[kind])
            self.assertEqual(option["risks"].get("passing_with_counterexample", 0), int(kind == "any_match"))
            self.assertEqual(option["resolved_unknown"], int(kind in ("any_match", "all_match")))
            self.assertEqual(option["changes"] is None, kind == "keep")
            preview = self.call("ontology", "impact", "-", "--at", AT, "--source-root", self.root,
                                "--expect-snapshot", option["snapshot_id"],
                                data={**combined["changes"], **(option["changes"] or {})})
            self.assertEqual(preview["summary"]["after"], option["summary"]["after"])
        self.assertEqual(self.database.read_bytes(), before)

    def test_same_value_is_not_the_same_as_one_path(self):
        draft, ids = self.pending()
        report = self.compare(draft, "--decision", "one", "--field", "v", "--item", ids["b"])
        group, = report["groups"]
        self.assertEqual(group["example"]["distinct_targets"], 2)
        self.assertEqual(group["all_vs_any"]["distinguishing_cases"], 0)
        self.assertIsNotNone(group["all_vs_any"]["next_test"])
        self.assertEqual(group["example"]["distinct_values"], 1)
        self.assertEqual([o["resolved_in_focus"] for o in group["options"]], [0, 1, 1, 1])
        self.assertFalse(any(o["focus"][0]["mixed_outcomes"] for o in group["options"]))
        for flags in (["--item", ids["a"]], ["--item", ids["d"]], ["--item", ids["b"], "--item", ids["b"]],
                      ["--field", "v"], ["--decision", "one", "--field", "none"], ["--decision", "unknown"]):
            self.compare(draft, *flags, error="invalid_data")
        self.compare(self.propose("--records", "log.jsonl"), error="invalid_data")
        self.compare(draft, workspace="other", error="invalid_data")

    def test_nested_requirement_only_allows_consensus(self):
        draft, _ = self.pending(nested=True)
        group, = self.compare(draft, "--all-pending")["groups"]
        self.assertEqual([o["kind"] for o in group["options"]], ["keep", "consensus"])

    def test_group_limit_and_scope_do_not_truncate_impact(self):
        definitions = [decision(f"test{i}", {"path": PATH, "property": "open"}) for i in range(9)]
        self.setup_notes(decision("out", {"path": PATH, "select": "exists"}), *definitions,
                         facts=[note("0"), note("1", open=True), note("2", open=False)])
        draft = self.select(self.raw(edge("a", "0", "1"), edge("b", "0", "2")))
        report = self.compare(draft, "--all-pending")
        self.assertEqual(len(report["groups"]), 8)
        self.assertEqual(report["omitted_groups"], [{"decision": "test8", "field": "v"}])
        last = self.compare(draft, "--all-pending", "--decision", "test8", "--field", "v")
        group, = last["groups"]
        self.assertEqual(group["decision"], "test8")
        self.assertFalse(last["omitted_groups"])
        self.assertTrue(all(o["summary"]["total"] == 30 for o in group["options"]))

    def test_keep_is_a_recordable_option_and_never_changes_the_evidence_review(self):
        draft, _ = self.pending()
        report = self.compare(draft, "--all-pending")
        keep = report["groups"][0]["options"][0]
        original = self.call("ontology", "show")
        db = Ontology("demo")
        saved = rule_review.record(db, self.root, draft, report, keep["option_id"], report["comparison_id"],
                                   "reviewer", "A designated reviewer must be unique")
        self.assertIsNone(saved["option"]["changes"])
        self.assertEqual(self.call("ontology", "show"), original)
        self.assertEqual(self.compare(draft, "--all-pending"), report)

    def test_source_backed_binding_can_reverse_a_previously_known_verdict(self):
        rule = decision("named", {})
        rule["bindings"] = {"open": {"property": "legacy"}}
        rule["policy"]["rules"][0]["require"]["field"] = "open"
        self.call("ontology", "apply", "-", data={
            "schema": {"object_types": [{"name": "Note", "properties": [
                {"name": key, "type": "boolean"} for key in ("open", "legacy")]}]},
            "facts": [note("0", open=True), note("1", open=False, legacy=True), note("2", legacy=True)],
            "decisions": [rule]})
        draft = self.select(self.raw(note("0", open=True)))
        group, = self.compare(draft)["groups"]
        keep, rebind = group["options"]
        self.assertEqual((keep["kind"], rebind["kind"]), ("keep", "rebind"))
        self.assertEqual(rebind["resolved_in_focus"], 1)
        self.assertEqual(rebind["risks"]["changed_outside_focus"], 2)
        self.assertEqual(rebind["risks"]["verdict_reversed"], 1)
        self.assertEqual(rebind["risks"]["became_unknown"], 1)
        self.assertEqual(rebind["summary"]["after"]["failed"], 1)

    def test_no_proposal_for_stale_evidence_or_missing_path(self):
        citation = {"source": "x.md", "locator": "L1", "sha256": sha256(b"old").hexdigest()}
        self.setup_notes(decision("one", {"path": PATH, "property": "open"}),
                         facts=[note("0"), note("1", open=True)],
                         relations=[dict(edge(key, "0", "1"), evidence=[citation]) for key in ("a", "b")])
        (self.root / "x.md").write_text("edited")
        result = self.compare(self.select(self.propose()))
        self.assertEqual(result["skipped"]["stale_path_evidence"], 1)
        self.assertEqual(result["skipped"]["missing_link"], 1)
        self.assertEqual(result["groups"], [])

    def test_path_comparisons_are_typed_and_keep_unresolved_paths_unknown(self):
        rules = [decision(mode, {"path": PATH, "property": "name",
                                 "select": {"mode": mode, "op": "in", "value": ["yes", "maybe"]}})
                 for mode in ("any", "all")]
        rules.append(decision("agreed", {"path": PATH, "property": "name", "select": "consensus"}))
        rules[-1]["policy"]["rules"][0]["require"]["value"] = "yes"
        routes = [edge("a", "0", "1"), edge("b", "0", "2"), edge("c", "1", "3"), edge("d", "1", "2")]
        self.setup_notes(*rules, facts=[note("0"), note("1", name="yes"), note("2"), note("3", name="no")],
                         relations=[dict(r, evidence=[{"source": "x.md", "locator": "L1"}]) for r in routes])
        audit = self.call("ontology", "impact", "--filter", "all")
        states = {(r["decision"], r["subject_id"]): r["after"]["status"] for r in audit["items"]}
        self.assertEqual(states["any", "0"], "passed")
        self.assertEqual(states["all", "1"], "failed")
        self.assertEqual(list(states.values()).count("unknown"), 10)
        for change in ({"value": [1]}, {"op": "gt", "value": "yes"}, {"mode": "first"}):
            broken = deepcopy(rules[0])
            broken["bindings"]["v"]["select"].update(change)
            self.call("ontology", "impact", "-", data={"decisions": [broken]}, error="invalid_data")
        invalid = decision("invalid", {"property": "open", "select": "consensus"})
        self.call("ontology", "impact", "-", data={"decisions": [invalid]}, error="invalid_data")

    def test_reject_edited_report_foreign_option_and_stale_source(self):
        draft, _ = self.pending()
        report = self.compare(draft, "--all-pending")
        key = report["groups"][0]["options"][1]["option_id"]
        db = Ontology("demo")
        altered = deepcopy(report)
        altered["groups"][0]["options"][1]["changes"] = None
        with self.assertRaises(WorkspaceError):
            rule_review.check(db, self.root, draft, altered, key)
        with self.assertRaises(ValueError):
            rule_review.check(db, self.root, draft, report, "wrong")
        with self.assertRaises(ApprovalRequired):
            rule_review.record(db, self.root, draft, report, key, "different", "reviewer", "reason")
        (self.root / "log.jsonl").write_text("")
        with self.assertRaises(ValueError):
            rule_review.check(db, self.root, draft, report, key)
        self.assertEqual(self.call("repair", "history", "--rules")["items"], [])

    def test_choice_requires_human_confirmation_and_never_activates_or_approves_evidence(self):
        draft, _ = self.pending()
        report = self.compare(draft, "--all-pending")
        options = report["groups"][0]["options"]
        selection = self.home / "selection.json"
        comparison = self.home / "comparison.json"
        selection.write_text(json.dumps(draft))
        comparison.write_text(json.dumps(report))
        args = ["repair", "choose", str(comparison), "--selection", str(selection), "--option",
                options[2]["option_id"], "--reason", "Every target matters", "--reviewer", "operator"]
        self.call(*args, error="approval_required")
        self.call("repair", "review", "-", data=report, error="invalid_data")

        def terminal(reply):
            stdin, err, out = StringIO(reply + "\n"), StringIO(), StringIO()
            stdin.isatty = err.isatty = lambda: True
            with patch("sys.stdin", stdin), redirect_stderr(err), redirect_stdout(out):
                code = main([*args, "--workspace", "demo", "--source-root", str(self.root), "--json"])
            return code, out.getvalue()

        phrase = "choose " + report["comparison_id"][:12] + " " + options[2]["option_id"][:12]
        initial = self.call("ontology", "history")
        self.assertEqual(terminal(""), (3, ""))
        self.assertEqual(self.call("repair", "history", "--rules")["items"], [])
        code, payload = terminal(phrase)
        self.assertEqual(code, 0)
        receipt = json.loads(payload)
        self.assertFalse(receipt["activated"] or receipt["evidence_approved"])
        self.assertEqual(receipt["option"], options[2])
        self.assertEqual(receipt["reviewer"], "operator")
        self.assertEqual(self.call("repair", "history", "--rules", "--id", 1), receipt)
        self.assertEqual(self.call("repair", "history", "--rules")["items"][0]["kind"], "all_match")
        self.assertEqual(self.call("repair", "history")["items"], [])
        self.assertEqual(self.call("ontology", "history"), initial)
        self.assertEqual(self.call("repair", "review", "-", data=draft), draft)
        self.assertNotEqual(terminal(phrase)[0], 0)
        self.call("ontology", "create", "second")
        self.assertEqual(self.call("repair", "history", "--rules", workspace="second")["items"], [])
        self.call("repair", "history", "--rules", "--id", 1, workspace="second", error="workspace_error")

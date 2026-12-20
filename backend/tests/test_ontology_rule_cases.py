"""Counterexamples are simulations. Acceptance answers must come from outside the engine."""

from copy import deepcopy
import json
import math

from p2o.ontology import rule_options, rule_review
from p2o.ontology.store import Ontology

if __package__:
    from .test_ontology_repair import RepairFixture, decision, edge, note
else:
    from test_ontology_repair import RepairFixture, decision, edge, note


def by_kind(group, kind):
    return next(o for o in group["options"] if o["kind"] == kind)


def pair(group, a="all_match", b="any_match"):
    return next(p for p in group["acceptance"]["pairs"] if p["options"] == [a, b])


def scenarios(group):
    return {q["scenario"]: q for q in group["acceptance"]["questions"]}


class BoundaryTests(RepairFixture):
    def simulate(self, proposal):
        selection = self.call("repair", "select", "-", data=proposal)
        self.selection = self.home / "selection.json"
        self.selection.write_text(json.dumps(selection))
        self.before = self.database.read_bytes()
        report = self.call("repair", "compare", "-", "--all-pending", data=selection)
        self.comparison = self.home / "comparison.json"
        self.comparison.write_text(json.dumps(report))
        self.assertEqual(self.database.read_bytes(), self.before)
        group, = report["groups"]
        return group

    def tied(self, *, kind="boolean", literal=True, op="eq", value=True, required=False, choices=None,
             veto=False, parallel=False):
        prop = {"name": "flag", "type": kind, "required": required, "enum_values": choices or []}
        one = decision("ready", {"path": [{"link": "CITES"}], "property": "flag"})
        one["policy"]["rules"][0]["require"].update(op=op, value=literal)
        if veto:
            one["bindings"]["allow"] = {"property": "allow"}
            one["policy"]["rules"].append({"id": "veto", "require": {"field": "allow", "op": "eq", "value": True}})
        self.call("ontology", "apply", "-", data={
            "schema": {"object_types": [{"name": "Note", "properties": [prop, {"name": "allow", "type": "boolean"}]}],
                       "link_types": [{"name": "CITES", "source_type": "Note", "target_type": "Note"}]},
            "facts": [note(str(i), flag=value, allow=False) for i in range(3)],
            "decisions": [one, decision("linked", {"path": [{"link": "CITES"}], "select": "exists"})]})
        return self.simulate(self.raw(edge("a", "0", "1"), edge("b", "0", "1" if parallel else "2")))

    def run_sheet(self, *flags, answers=None, **kwargs):
        args = ["repair", "test", self.comparison, "--selection", self.selection, *flags]
        if answers is not None:
            args.extend(["--answers", "-"])
        return self.call(*args, data=answers, **kwargs)

    def test_tie_broken_without_changing_workspace_or_observed_counts(self):
        group = self.tied()
        test = pair(group)
        self.assertEqual(test["observed_differences"], 0)
        self.assertEqual(test["status"], "counterexample")
        questions = scenarios(group)
        mixed = questions["mixed"]
        self.assertEqual(test["witness_id"], mixed["question_id"])
        self.assertEqual(mixed["inputs"]["values"], [True, False])
        self.assertEqual(mixed["verdicts"], dict(keep="unknown", consensus="unknown",
                                                 all_match="failed", any_match="passed"))
        self.assertEqual(questions["partial"]["verdicts"]["all_match"], "unknown")
        self.assertEqual(questions["partial"]["verdicts"]["any_match"], "passed")
        self.assertEqual(questions["partial_miss"]["verdicts"]["all_match"], "failed")
        self.assertEqual(questions["partial_miss"]["verdicts"]["any_match"], "unknown")
        self.assertEqual(set(questions["no_path"]["verdicts"].values()), {"unknown"})
        self.assertEqual(questions["same_match"]["verdicts"]["keep"], "unknown")
        self.assertEqual(questions["same_match"]["verdicts"]["consensus"], "passed")
        for option in group["options"]:
            self.assertEqual(option["summary"]["total"], 6)
        self.assertEqual(self.call("repair", "history", "--rules")["items"], [])
        self.assertEqual(self.database.read_bytes(), self.before)

    def test_closed_enum_cannot_invent_an_illegal_counterexample(self):
        choices = ["draft", "review"]
        group = self.tied(kind="enum", literal=choices, op="in", value="draft", required=True, choices=choices)
        self.assertEqual(pair(group)["status"], "unresolved")
        self.assertIsNone(pair(group)["witness_id"])
        self.assertEqual(group["acceptance"]["limitations"], {"no_failing_value": 1})
        cases = scenarios(group)
        self.assertFalse({"mixed", "partial", "single_miss"}.intersection(cases))
        self.assertEqual(cases["different_matches"]["verdicts"]["consensus"], "unknown")
        for question in cases.values():
            self.assertTrue(set(question["inputs"]["values"]) <= set(choices))

    def test_string_in_with_all_observed_values_admits_a_new_string(self):
        allowed = ["synthetic-value-0", "beta"]
        group = self.tied(kind="string", value="beta", op="in", literal=allowed, required=True)
        cases = scenarios(group)
        self.assertEqual(len(cases), 7)
        self.assertNotIn(cases["mixed"]["inputs"]["values"][1], allowed)
        self.assertEqual(pair(group)["synthetic_differences"], 1)

    def test_one_owner_cannot_supply_two_contradictory_values(self):
        group = self.tied(parallel=True)
        self.assertNotIn("mixed", scenarios(group))
        self.assertGreater(group["acceptance"]["limitations"]["shared_owner"], 0)
        self.assertEqual(pair(group)["status"], "unresolved")

    def test_subject_limit_does_not_reduce_observed_coverage(self):
        self.setup_notes(decision("linked", {"path": [{"link": "CITES"}], "select": "exists"}),
                         decision("ready", {"path": [{"link": "CITES"}], "property": "open"}),
                         facts=[note(str(i), open=True) for i in range(11)])
        group = self.simulate(self.raw(*(edge(f"{i}-{j}", str(i), j) for i in range(9) for j in ("9", "10"))))
        self.assertEqual(len(group["acceptance"]["subjects"]), 8)
        self.assertEqual(group["acceptance"]["omitted_subjects"], 1)
        self.assertEqual(group["triggered"], 9)
        self.assertEqual(by_kind(group, "keep")["summary"]["total"], 22)

    def test_edge_properties_on_parallel_paths_are_independent(self):
        self.setup_notes(decision("linked", {"path": [{"link": "CITES"}], "select": "exists"}),
                         decision("ready", {"path": [{"link": "CITES"}], "edge_property": "checked"}))
        group = self.simulate(self.raw(edge("a", "0", "1", checked=True), edge("b", "0", "1", checked=True)))
        self.assertEqual(pair(group)["status"], "counterexample")
        self.assertEqual(scenarios(group)["mixed"]["inputs"]["owners"], 2)

    def test_other_requirements_can_mask_a_real_field_difference(self):
        group = self.tied(veto=True)
        self.assertEqual(pair(group)["status"], "unresolved")
        self.assertEqual(set(scenarios(group)["mixed"]["verdicts"].values()), {"failed"})

    def test_number_at_and_either_side_of_threshold(self):
        group = self.tied(kind="number", literal=2.5, value=3, op="gt", required=True)
        cases = scenarios(group)
        for scenario, v in [("below", math.nextafter(2.5, -math.inf)), ("at", 2.5),
                            ("above", math.nextafter(2.5, math.inf))]:
            self.assertEqual(cases[scenario]["inputs"]["values"], [v])
            self.assertEqual(set(cases[scenario]["verdicts"].values()), {"passed" if v > 2.5 else "failed"})

    def test_integral_field_with_fractional_threshold(self):
        group = self.tied(kind="integer", literal=3.25, value=4, op="gte")
        cases = scenarios(group)
        self.assertNotIn("at", cases)
        self.assertEqual(cases["below"]["inputs"]["values"], [3])
        self.assertEqual(cases["above"]["inputs"]["values"], [4])

    def test_rebind_cases_include_both_fields(self):
        rule = decision("named", {})
        rule["bindings"] = {"open": {"property": "paths"}}
        rule["policy"]["rules"][0]["require"]["field"] = "open"
        self.call("ontology", "apply", "-", data={
            "schema": {"object_types": [{"name": "Note", "properties": [
                {"name": key, "type": "boolean"} for key in ("open", "paths")]}]},
            "facts": [note("0", open=True)], "decisions": [rule]})
        group = self.simulate(self.raw(note("0", open=True)))
        case = scenarios(group)["original_miss"]
        self.assertEqual(case["inputs"], {"paths": False, "open": True})
        self.assertIn("same record", case["question"])
        self.assertEqual(case["verdicts"], {"keep": "failed", "rebind": "passed"})

    def test_blank_questions_are_blind_and_partial_answers_never_pass(self):
        group = self.tied()
        blank = self.run_sheet()
        self.assertEqual(blank, self.run_sheet())
        self.assertTrue(all(q["expected"] is None and "verdicts" not in q for q in blank["items"]))
        self.assertEqual({r["status"] for r in self.run_sheet(answers=blank)["results"]}, {"unanswered"})
        mixed, = [q for q in blank["items"] if q["scenario"] == "mixed"]
        mixed["expected"] = "failed"
        scores = self.run_sheet(answers=blank)
        self.assertEqual({r["kind"] for r in scores["results"] if r["status"] == "partial"}, {"all_match"})
        self.run_sheet("--option", by_kind(group, "all_match")["option_id"], answers=blank, error="invalid_data")
        self.assertEqual(self.database.read_bytes(), self.before)

    def test_independent_answer_contract_and_nonzero_failure_exit(self):
        group = self.tied()
        answers = self.run_sheet()
        for question in answers["items"]:
            inputs = question["inputs"]["values"]
            question["expected"] = ("failed" if False in inputs else "unknown"
                                    if not inputs or None in inputs else "passed")
        scores = self.run_sheet(answers=answers)
        self.assertEqual([r["kind"] for r in scores["results"] if r["status"] == "passed"], ["all_match"])
        passed = self.run_sheet("--option", by_kind(group, "all_match")["option_id"], answers=answers)
        self.assertEqual(passed["results"][0]["status"], "passed")
        self.run_sheet("--option", by_kind(group, "any_match")["option_id"], answers=answers, error="acceptance_failed")
        self.run_sheet("--option", "wrong", answers=answers, error="invalid_data")
        self.assertEqual(self.database.read_bytes(), self.before)

    def test_refuse_modified_questions_foreign_answers_edited_report_and_stale_source(self):
        self.tied()
        blank = self.run_sheet()
        for change in ({"question_id": "tampered"}, {"expected": "yes"}, {"inputs": {}}, {"verdicts": {}}):
            modified = deepcopy(blank)
            modified["items"][0].update(change)
            self.run_sheet(answers=modified, error="invalid_data")
        self.run_sheet(answers={**blank, "comparison_id": "stale"}, error="invalid_data")
        self.run_sheet(answers={**blank, "items": []}, error="invalid_data")
        original = self.comparison.read_text()
        modified = json.loads(original)
        modified["groups"][0]["acceptance"]["questions"][0]["verdicts"]["keep"] = "passed"
        self.comparison.write_text(json.dumps(modified))
        self.run_sheet(error="workspace_error")
        self.comparison.write_text(original)
        with (self.root / "log.jsonl").open("a") as stream:
            stream.write("\n")
        self.run_sheet(error="workspace_error")
        self.assertEqual(self.database.read_bytes(), self.before)

    def test_legacy_comparisons_still_verify_without_synthetic_claims(self):
        self.tied()
        selection = json.loads(self.selection.read_text())
        db = Ontology("demo")
        original = rule_options.compare_options(db, self.root, selection, all_pending=True, include_cases=False)
        self.assertEqual(original["schema_version"], "p2o.rule-comparison.v1")
        self.assertNotIn("acceptance", original["groups"][0])
        self.assertEqual(rule_review.verify(db, self.root, selection, original), original)
        self.comparison.write_text(json.dumps(original))
        self.run_sheet(error="invalid_data")

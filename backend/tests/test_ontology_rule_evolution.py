"""A changed verdict is a regression until an independent requirement explains it."""

from copy import deepcopy
import json
from unittest.mock import patch

if __package__:
    from .test_ontology_rule_publish import ReleaseFixture, edge, note
else:
    from test_ontology_rule_publish import ReleaseFixture, edge, note


class EvolutionTests(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.first = self.publish()
        self.policy = self.root / "policy.md"
        self.policy.write_text("One approval is sufficient. Wait if a missing response could still change the result.\n")
        self.change, self.req, self.plan = [self.home / f"{p}.json" for p in ("edit", "requirement", "proposal")]
        self.change.write_text(json.dumps(self.options["any_match"]["changes"]))
        self.requirement = {
            "format": "p2o.requirement.v1", "id": "review-policy", "revision": 2,
            "decision": "ready", "field": "v", "statement": "One approval suffices. Wait on unresolved votes.",
            "citation": {"source": "policy.md", "locator": "L1"},
            "expectations": [
                {"scenario": "mixed", "previous": "failed", "expected": "passed"},
                {"scenario": "partial", "previous": "unknown", "expected": "passed"},
                {"scenario": "partial_miss", "previous": "failed", "expected": "unknown"},
            ],
        }
        self.pins = ["--requirement", self.req, "--source-root", self.root]
        self.release = ["ontology", "publish", self.change, "--proposal", self.plan, *self.pins,
                        "--reason", "New review policy", "--reviewer", "reviewer"]

    def evolve(self, *, error=None):
        self.req.write_text(json.dumps(self.requirement))
        result = self.call("ontology", "evolve", self.change, *self.pins, error=error)
        if not error:
            self.plan.write_text(json.dumps(result))
        return result

    def test_explanation_does_not_disable_the_normal_regression_gate(self):
        before = self.database.read_bytes()
        raw = self.call("ontology", "evolve", self.change)
        self.assertEqual((raw["classification"], raw["state"]), ("regression", "blocked"))
        self.assertEqual(len(raw["regressions"]), 3)
        self.assertFalse(raw["adjustments"])
        plan = self.evolve()
        self.assertEqual((plan["classification"], plan["state"]), ("requirement_change_candidate", "needs_review"))
        self.assertFalse(plan["semantics_checked"])
        self.assertEqual(len(plan["requirement"]["citation"]["sha256"]), 64)
        self.assertNotIn(self.policy.read_text().strip(), json.dumps(plan))
        self.assertEqual(len(plan["adjustments"]), 3)
        self.assertEqual(plan["regressions"], [])
        self.assertEqual({k: v["passed"] for k, v in plan["scores"].items()}, {
            "current_vs_current": 8, "proposed_vs_current": 5, "current_vs_revised": 5, "proposed_vs_revised": 8})
        self.assertEqual(plan["live"]["summary"]["status_changed"], 0)
        self.assertEqual(plan, self.evolve())
        self.call("ontology", "regress", self.change, error="acceptance_failed")
        self.call("ontology", "publish", self.change, "--reason", "Skip", "--dry-run", error="acceptance_failed")
        self.call(*self.release, error="approval_required")
        preview = self.call(*self.release, "--dry-run")
        self.terminal(self.release, preview, cancel=True, error="approval_required")
        self.assertEqual(before, self.database.read_bytes())

    def test_two_policy_changes_do_not_rewrite_the_original_suite(self):
        plan = self.evolve()
        second = self.terminal(self.release, self.call(*self.release, "--dry-run"))
        self.assertEqual(second["amendments"], plan["adjustments"])
        self.assertEqual(second["origin"]["proposal_id"], plan["proposal_id"])
        self.assertEqual(second["origin"]["requirement"], plan["requirement"])
        self.assertEqual(second["reviewer"], "reviewer")
        self.assertEqual(second["previous_release_id"], self.first["release_id"])
        self.assertEqual(self.call("ontology", "releases")["items"][0]["adjusted_questions"], 3)
        self.assertEqual(self.call("ontology", "show")["relations"], 0)
        self.call("ontology", "regress", self.change)
        self.change.write_text(json.dumps(self.options["all_match"]["changes"]))
        self.call("ontology", "regress", self.change, error="acceptance_failed")
        self.call("ontology", "rollback", "--revision", self.first["revision"], "--expect-revision",
                  second["revision"], error="acceptance_failed")
        self.evolve(error="workspace_error")
        self.policy.write_text("Restore the veto. A missing response without a veto is unresolved.")
        self.requirement.update(revision=3, statement="Restore the veto.")
        for e in self.requirement["expectations"]:
            e["previous"], e["expected"] = e["expected"], e["previous"]
        reversal = self.evolve()
        self.assertEqual({(a["version"], a["expected_since"]) for a in reversal["adjustments"]}, {(1, 2)})
        third = self.terminal(self.release, self.call(*self.release, "--dry-run"))
        self.assertEqual(third["version"], 3)
        for path in (self.policy, self.req, self.plan, self.change):
            path.unlink()
        for version in (1, 2, 3):
            self.assertEqual(self.call("ontology", "regress", "--version", version)["passed"], 8)
        self.assertEqual(self.call("ontology", "releases", "--version", 1)["questions"], self.first["questions"])
        self.assertEqual(self.call("ontology", "releases", "--version", 2)["amendments"], second["amendments"])
        self.assertEqual(self.call("ontology", "regress")["passed"], 8)

    def test_partial_scope_cannot_excuse_unrelated_regressions(self):
        item = next(q for q in self.first["questions"] if q["scenario"] == "mixed")
        self.requirement["expectations"] = [dict(self.requirement["expectations"][0],
                                                 version=1, question_id=item["question_id"])]
        result = self.evolve()
        self.assertEqual((result["classification"], result["state"]), ("mixed", "blocked"))
        self.assertEqual(len(result["adjustments"]), 1)
        self.assertEqual({r["scenario"] for r in result["regressions"]}, {"partial", "partial_miss"})
        self.call(*self.release, "--dry-run", error="approval_required")
        self.assertEqual(self.call("ontology", "show")["revision"], self.first["revision"])

    def test_changed_expectation_must_be_satisfied_and_address_a_real_case(self):
        self.requirement["expectations"][0]["expected"] = "unknown"
        result = self.evolve()
        self.assertEqual(result["classification"], "requirement_mismatch")
        mismatch, = [a for a in result["adjustments"] if a["scenario"] == "mixed"]
        self.assertEqual((mismatch["actual"], mismatch["expected"]), ("passed", "unknown"))
        self.assertEqual(result["scores"]["proposed_vs_revised"]["failed"], 1)
        self.call(*self.release, "--dry-run", error="approval_required")
        self.requirement["expectations"][0]["expected"] = "passed"
        self.requirement["expectations"].append({"scenario": "absent", "previous": "failed", "expected": "unknown"})
        result = self.evolve()
        self.assertEqual(result["unmatched_expectations"], [3])
        self.assertEqual(result["state"], "blocked")
        self.call(*self.release, "--dry-run", error="approval_required")

    def test_invalid_or_ambiguous_scope_and_unverifiable_citation(self):
        req = self.requirement
        for overrides in ({"decision": "other"}, {"revision": 0}, {"field": "typo"},
                          {"citation": {"source": "../policy.md", "locator": "L1"}},
                          {"citation": {"source": "policy.md", "locator": "L2"}},
                          {"citation": dict(req["citation"], sha256="0" * 64)},
                          {"expectations": req["expectations"] * 2},
                          {"expectations": [dict(req["expectations"][0], version=1)]},
                          {"expectations": [dict(req["expectations"][0], expected="failed")]}):
            with self.subTest(overrides=overrides):
                self.requirement = {**req, **overrides}
                self.evolve(error="invalid_data")

    def test_unrelated_rule_change_needs_separate_review(self):
        extra = deepcopy(self.options["any_match"]["changes"])
        extra["decisions"][0]["policy"]["rules"][0]["id"] = "new-id"
        self.change.write_text(json.dumps(extra))
        self.assertEqual(self.evolve()["classification"], "outside_scope")
        self.call(*self.release, "--dry-run", error="approval_required")
        self.change.write_text(json.dumps(self.edit()))
        self.assertEqual(self.call("ontology", "evolve", self.change)["classification"], "compatible")

    def test_recheck_source_and_proposal_even_after_terminal_preview(self):
        before = self.database.read_bytes()
        plan = self.evolve()
        self.plan.write_text(json.dumps(dict(plan, regressions=[{}])))
        self.call(*self.release, "--dry-run", error="workspace_error")
        self.evolve()
        preview = self.call(*self.release, "--dry-run")
        self.terminal(self.release, preview, error="workspace_error",
                      on_confirm=lambda: self.policy.write_text("Veto required."))
        self.assertEqual(self.database.read_bytes(), before)

    def test_live_effect_and_stale_workspace(self):
        self.evolve()
        links = [dict(link, evidence=[{"source": "log.md", "locator": "L1"}])
                 for link in (edge("a", "0", "1"), edge("b", "0", "2"))]
        self.call("ontology", "apply", "-", "--expect-revision", self.first["revision"],
                  data={"relations": links, "facts": [note("1", open=False)]})
        self.call(*self.release, "--dry-run", error="workspace_error")
        live = self.evolve()["live"]
        self.assertEqual(live["summary"]["status_changed"], 1)
        row, = live["affected"]
        self.assertEqual((row["decision"], row["subject_id"], row["before"], row["after"]),
                         ("ready", "0", "failed", "passed"))

    def test_no_amendments_across_decisions_with_identical_fields(self):
        self.choose("other")
        self.publish()
        result = self.evolve()
        self.assertEqual({e["version"] for e in result["adjustments"]}, {1})
        self.assertEqual(result["scores"]["proposed_vs_current"]["passed"], 13)
        receipt = self.terminal(self.release, self.call(*self.release, "--dry-run"))
        self.assertEqual(receipt["regression"]["passed"], 16)
        self.assertEqual(self.call("ontology", "regress", "--version", 2)["passed"], 16)
        self.call("ontology", "regress", "-", data=self.options["any_match"]["changes"],
                  error="acceptance_failed")

    def test_missing_coverage_and_broken_baseline_block_amendments(self):
        untested = deepcopy(self.options["any_match"]["changes"])
        untested["decisions"][0]["name"] = "other"
        result = self.call("ontology", "evolve", "-", data=untested)
        self.assertEqual((result["classification"], result["state"]), ("no_tests", "blocked"))
        with patch("p2o.ontology.rule_history._verdict", side_effect=ValueError):
            plan = self.evolve()
            self.assertEqual((plan["classification"], plan["state"]), ("baseline_failed", "blocked"))
            self.assertEqual(len(plan["baseline_failures"]), 8)
            self.assertEqual(plan["adjustments"], [])
            self.call(*self.release, "--dry-run", error="approval_required")

    def test_complete_counts_and_paged_effects(self):
        subjects = [str(i) for i in range(3, 104)]
        links = [dict(edge(f"{s}-{t}", s, t), evidence=[{"source": "votes.md", "locator": "L1"}])
                 for s in subjects for t in ("1", "2")]
        self.call("ontology", "apply", "-", "--expect-revision", self.first["revision"],
                  data={"facts": [note("1", open=False)] + [note(s) for s in subjects], "relations": links})
        live = self.evolve()["live"]
        self.assertEqual((live["summary"]["status_changed"], live["matched"], live["next_offset"]),
                         (101, 101, 100))
        rest = self.call("ontology", "impact", self.change, "--filter", "effects", "--offset", live["next_offset"])
        self.assertEqual({r["subject_id"] for r in live["affected"] + rest["items"]}, set(subjects))

    def test_no_implicit_approval_of_a_different_rule_or_requirement(self):
        self.evolve()
        before = self.database.read_bytes()
        preview = self.call(*self.release, "--dry-run")
        self.requirement["revision"] += 1
        self.terminal(self.release, preview, error="approval_required", on_confirm=self.evolve)
        self.change.write_text(json.dumps(self.edit()))
        self.call(*self.release, "--dry-run", error="workspace_error")
        self.assertEqual(self.database.read_bytes(), before)

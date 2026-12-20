"""Source monitoring finds dependencies without silently editing data or grading policies."""

import json
from unittest.mock import patch

from p2o.ontology.requirement_audit import watch
from p2o.ontology.store import Ontology

if __package__:
    from .test_ontology_rule_publish import ReleaseFixture, edge
else:
    from test_ontology_rule_publish import ReleaseFixture, edge


VETO = "Every reviewer must approve. A rejection vetoes the release."
ONE = "One approval suffices. Wait if a missing response could change the result."


class SourceTests(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.first = self.publish()
        self.policy = self.root / "policy.md"
        self.policy.write_text(VETO + "\n")
        self.reference = dict(format="p2o.requirement.v1", id="approval", revision=1, decision="ready",
                              field="v", statement="All must approve.", citation=dict(source="policy.md", locator="L1"))
        self.req, self.change, self.plan = [self.home / f"{p}.json" for p in ("request", "edit", "plan")]
        self.track = ["ontology", "track", self.req, "--source-root", self.root, "--reason", "Review original policy"]
        self.pins = ["--requirement", self.req, "--source-root", self.root]
        self.release = ["ontology", "publish", self.change, "--proposal", self.plan, *self.pins,
                        "--reason", "New approval policy", "--reviewer", "reviewer"]

    def audit(self, *flags, **kwargs):
        return self.call("ontology", "audit-sources", "--source-root", self.root, *flags, **kwargs)

    def register(self, ref=None):
        self.req.write_text(json.dumps(ref or self.reference))
        preview = self.call(*self.track, "--dry-run")
        return self.terminal(self.track, preview)

    def any_policy(self):
        self.policy.write_text(ONE + "\n")
        self.req.write_text(json.dumps(dict(self.reference, revision=2, statement="One approval is sufficient.",
                                             expectations=[
                                                 dict(scenario="mixed", previous="failed", expected="passed"),
                                                 dict(scenario="partial", previous="unknown", expected="passed"),
                                                 dict(scenario="partial_miss", previous="failed", expected="unknown"),
                                             ])))
        self.change.write_text(json.dumps(self.options["any_match"]["changes"]))
        plan = self.call("ontology", "evolve", self.change, *self.pins)
        self.plan.write_text(json.dumps(plan))
        return self.terminal(self.release, self.call(*self.release, "--dry-run"))

    def test_untracked_and_reviewed_registration_on_existing_suite(self):
        initial = self.audit()
        self.assertEqual((initial["state"], initial["tracked"]), ("no_requirements", 0))
        self.assertEqual({f["decision"]: f["cases"] for f in initial["untracked"]},
                         {"other": 0, "ready": 8, "linked": 0})
        receipt = self.register()
        self.assertEqual(receipt["origin"]["kind"], "source_review")
        self.assertEqual(receipt["revision"], self.first["revision"])
        self.assertEqual(receipt["regression"]["passed"], 8)
        self.assertEqual(receipt["added_questions"], 0)
        self.assertEqual(receipt["version"], 2)
        report = self.audit()
        self.assertEqual(report["counts"], {"unchanged": 1})
        self.assertEqual({u["decision"] for u in report["untracked"]}, {"other", "linked"})
        self.assertEqual(self.audit(), report)
        self.assertNotIn(VETO, json.dumps(receipt))
        self.policy.write_text(VETO + "\nUnrelated update elsewhere in the file")
        self.assertEqual(self.audit(), report)

    def test_track_needs_an_actual_covered_field_a_revision_and_fresh_approval(self):
        before = self.database.read_bytes()
        self.req.write_text(json.dumps(self.reference))
        preview = self.call(*self.track, "--dry-run")
        self.call(*self.track, error="approval_required")
        self.terminal(self.track, preview, error="approval_required", cancel=True)
        self.terminal(self.track, preview, error="approval_required", on_confirm=lambda: self.policy.write_text(ONE))
        for key, value, error in [("field", "absent", "invalid_data"), ("decision", "other", "approval_required"),
                                  ("expectations", [], "invalid_data"), ("revision", 0, "invalid_data")]:
            self.req.write_text(json.dumps(dict(self.reference, **{key: value})))
            self.call(*self.track, "--dry-run", error=error)
        self.assertEqual(self.database.read_bytes(), before)
        self.policy.write_text(VETO)
        self.register()
        self.call(*self.track, "--dry-run", error="workspace_error")

    def test_novel_clause_requires_interpretation_and_only_exposes_text_by_opt_in(self):
        self.register()
        release = self.any_policy()
        before = self.database.read_bytes()
        self.policy.write_text("A lead reviewer must approve.")
        report = self.audit()
        self.assertEqual((report["state"], report["tracked"]), ("review_required", 1))
        item, = report["requirements"]
        self.assertEqual(item["version"], release["version"])
        self.assertEqual((item["rule_ids"], item["status"]), (["ok"], "changed"))
        self.assertNotIn("lead reviewer", json.dumps(report))
        self.assertEqual(self.audit("--excerpts")["requirements"][0]["untrusted_excerpt"], self.policy.read_text())
        self.assertEqual(len(item["questions"]), 8)
        direct = [q for q in item["questions"] if q["priority"] == "direct"]
        self.assertEqual({q["scenario"] for q in direct}, {"mixed", "partial", "partial_miss"})
        self.assertEqual({q["expected_since"] for q in direct}, {3})
        self.assertEqual({q["expected"] for q in direct}, {"passed", "unknown"})
        action = item["action"]
        self.assertEqual(action["state"], "needs_interpretation")
        self.assertEqual(action["requirement"]["revision"], 3)
        self.assertEqual(action["requirement"]["expectations"], [])
        self.assertEqual({q["question_id"] for q in action["answer_draft"]}, {q["question_id"] for q in direct})
        self.assertTrue(all(q["expected"] is None for q in action["answer_draft"]))
        self.assertIsNone(action["requirement"]["statement"])
        self.assertFalse(report["semantics_checked"])
        self.assertEqual(before, self.database.read_bytes())

    def test_previous_approved_wording_builds_a_pinned_proposal_with_no_automatic_write(self):
        old = self.register()
        active = self.any_policy()
        self.policy.write_text(VETO)
        before = self.database.read_bytes()
        item, = self.audit()["requirements"]
        action = item["action"]
        self.assertEqual((action["kind"], action["matched_version"]), ("revisit_policy", old["version"]))
        self.assertEqual(action["state"], "needs_review")
        self.assertEqual(len(action["requirement"]["expectations"]), 3)
        self.assertTrue(all(e["version"] == 1 for e in action["requirement"]["expectations"]))
        self.assertEqual(action["proposal"]["scores"]["proposed_vs_current"]["passed"], 5)
        self.assertEqual(action["proposal"]["scores"]["proposed_vs_revised"]["passed"], 8)
        self.assertEqual(action["proposal"]["previous_release_id"], active["release_id"])
        for path, key in [(self.change, "change"), (self.plan, "proposal"), (self.req, "requirement")]:
            path.write_text(json.dumps(action[key]))
        preview = self.call(*self.release, "--dry-run")
        self.call(*self.release, error="approval_required")
        self.terminal(self.release, preview, error="invalid_data", on_confirm=lambda: self.policy.write_text("Edited"))
        self.assertEqual(before, self.database.read_bytes())
        self.policy.write_text(VETO)
        fourth = self.terminal(self.release, preview)
        self.assertEqual(fourth["version"], 4)
        self.assertEqual(self.audit()["counts"], {"unchanged": 1})
        for version in range(1, 5):
            self.assertEqual(self.call("ontology", "regress", "--version", version)["passed"], 8)
        self.assertEqual(self.call("ontology", "show")["relations"], 0)

    def test_moved_multiline_range_only_proposes_a_reference_and_requires_confirmation(self):
        self.policy.write_text("A\nB\nC")
        self.register(dict(self.reference, citation=dict(source="policy.md", locator="L2-L3")))
        self.policy.write_text("Summary\nA\nB\nC")
        item, = self.audit()["requirements"]
        self.assertEqual(item["status"], "moved")
        self.assertNotIn("questions", item)
        self.assertEqual(item["action"]["kind"], "review_location")
        ref = item["action"]["reference"]
        self.assertEqual(ref["citation"]["locator"], "L3-L4")
        self.assertEqual(ref["citation"]["sha256"], item["citation"]["sha256"])
        self.assertEqual(self.audit()["counts"], {"moved": 1})
        receipt = self.register(ref)
        self.assertEqual(receipt["revision"], self.first["revision"])
        self.assertEqual(self.audit()["counts"], {"unchanged": 1})

    def test_history_does_not_offer_to_replace_another_requirements_answers(self):
        self.register()
        self.policy.write_text("Revised explanation of the veto.")
        self.register(dict(self.reference, revision=2, statement="A veto still wins."))
        self.reference.update(id="independent")
        self.any_policy()
        self.policy.write_text(VETO)
        original, other = self.audit()["requirements"]
        self.assertEqual(original["id"], "approval")
        self.assertEqual(original["action"]["state"], "needs_interpretation")
        self.assertNotIn("proposal", original["action"])
        self.assertEqual(len(original["action"]["answer_draft"]), 5)
        self.assertEqual(len(other["action"]["answer_draft"]), 3)
        related = {q["question_id"] for q in original["action"]["answer_draft"]}
        self.assertFalse(related & {q["question_id"] for q in other["action"]["answer_draft"]})

    def test_wrong_root_and_old_unpinned_facts_do_not_report_verified(self):
        self.register()
        self.call("ontology", "audit-sources", "--source-root", self.policy, error="invalid_data")
        self.call("ontology", "apply", "-", "--expect-revision", self.first["revision"],
                  data={"facts": [dict(type="Note", id="3", evidence=[dict(source="n.md", locator="L1")])]})
        report = self.audit("--evidence-root", self.root)
        self.assertEqual(report["evidence"]["counts"]["unpinned"], 1)
        self.assertEqual(report["state"], "review_required")

    def test_lost_or_ambiguous_sources_never_generate_new_answers(self):
        self.register()
        for body, status in [("\n", "removed"), ("\n" + VETO + "\n" + VETO, "ambiguous"),
                             (None, "missing"), (b"\xff", "unreadable")]:
            if body is None:
                self.policy.unlink()
            elif isinstance(body, bytes):
                self.policy.write_bytes(body)
            else:
                self.policy.write_text(body)
            item, = self.audit("--excerpts")["requirements"]
            self.assertEqual(item["status"], status)
            self.assertEqual(item["action"], {"state": "blocked", "kind": "locate_source"})
            self.assertNotIn("untrusted_excerpt", item)
        self.policy.unlink()
        self.policy.symlink_to(self.req)
        self.assertEqual(self.audit("--excerpts")["counts"], {"unreadable": 1})

    def test_evidence_changes_are_not_policy_edits(self):
        self.register()
        source = self.root / "links.txt"
        source.write_text("A\nB")
        links = [dict(edge(k, "0", target), evidence=[dict(source="links.txt", locator="L"+target)])
                 for k, target in (("a", "1"), ("b", "2"))]
        self.call("ontology", "apply", "-", "--source-root", self.root, "--expect-revision", self.first["revision"],
                  data={"relations": links})
        pins = ["--evidence-root", self.root]
        before = self.database.read_bytes()
        self.assertEqual(self.audit(*pins)["evidence"]["counts"]["unchanged"], 2)
        source.write_text("A\nedited")
        self.assertIsNone(self.audit()["evidence"])
        result = self.audit(*pins)
        self.assertEqual(result["counts"], {"unchanged": 1})
        self.assertEqual(result["state"], "review_required")
        changes = result["evidence"]
        self.assertEqual(changes["action"], "review_evidence")
        record, = changes["records"]
        self.assertEqual((record["id"], record["kind"]), ("b", "relation"))
        self.assertEqual(record["sources"][0]["status"], "changed")
        self.assertEqual({(r["decision"], r["subject_id"]) for r in changes["affected"]},
                         {("ready", "0"), ("linked", "0"), ("other", "0")})
        self.assertNotIn("action", result["requirements"][0])
        self.assertEqual(self.database.read_bytes(), before)

    def test_only_simulations_using_an_edited_pending_link_need_input_review(self):
        self.register()
        flags = ["--evidence-root", self.root]
        self.assertEqual(self.audit(*flags)["evidence"]["simulated_links"]["counts"], {"unchanged": 2})
        path = self.root / "log.jsonl"
        first, second = path.read_text().splitlines()
        path.write_text(first + "\n" + second + " updated")
        report = self.audit(*flags)
        self.assertEqual(report["state"], "review_required")
        self.assertEqual(report["counts"], {"unchanged": 1})
        self.assertEqual(report["evidence"]["affected"], [])
        hit, = report["evidence"]["simulated_links"]["changes"]
        items = json.loads(self.selection.read_text())["items"]
        self.assertEqual(hit["item_id"], next(i["item_id"] for i in items if i["record"]["id"] == "b"))
        self.assertEqual(hit["rule_ids"], ["ok"])
        expected = {q["question_id"] for q in self.first["questions"] if q["inputs"]["paths"] == 2}
        self.assertTrue(expected)
        self.assertEqual(set(hit["question_ids"]), expected)
        self.assertEqual(self.call("ontology", "regress")["passed"], 8)
        self.assertEqual(self.call("ontology", "show")["relations"], 0)

    def test_prior_wording_with_multiple_approved_meanings_stays_unresolved(self):
        self.register()
        # A second independent interpretation of identical wording must not win by recency.
        self.any_policy()
        self.policy.write_text(VETO)
        self.register(dict(self.reference, revision=3, statement="One approval is sufficient."))
        self.policy.write_text("Use reviewer discretion.")
        self.register(dict(self.reference, revision=4, statement="Use discretion."))
        self.policy.write_text(VETO)
        row, = self.audit()["requirements"]
        self.assertEqual(row["action"]["state"], "needs_interpretation")
        self.assertEqual(row["action"]["reason"], "ambiguous_history")
        self.assertNotIn("proposal", row["action"])

    def test_watch_skips_identical_polls_and_reopens_sources(self):
        self.register()
        self.audit("--watch", "0", error="invalid_request")
        actions = iter([lambda: None, lambda: self.policy.write_text(ONE)])
        with patch("p2o.ontology.requirement_audit.sleep", side_effect=lambda _: next(actions)()) as nap:
            reports = watch(Ontology("demo"), self.root, interval=1)
            self.assertEqual(next(reports)["counts"], {"unchanged": 1})
            self.assertEqual(next(reports)["counts"], {"changed": 1})
            self.assertEqual(nap.call_count, 2)
            reports.close()

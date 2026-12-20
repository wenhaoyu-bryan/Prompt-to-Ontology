"""A review queue consolidates the workload without approving a clause or discarding any source."""

from copy import deepcopy
import json
import sqlite3

if __package__:
    from .test_ontology_repair import RepairFixture
else:
    from test_ontology_repair import RepairFixture


def analysis(report, **claims):
    return dict(format="p2o.triage-analysis.v1", corpus_id=report["corpus_id"], **claims)


def pair(a, b, relation="equivalent"):
    return dict(left=a, right=b, relation=relation, reason="Compare the cited obligations in both handbooks")


class TriageTests(RepairFixture):
    def setUp(self):
        super().setUp()
        self.source = ["--source-root", self.root]

    def write(self, name, text):
        path = self.root / name
        path.write_text(text)
        return path

    def report(self, hints=None, **kwargs):
        return self.call("ontology", "triage", *self.source, *(["--analysis", "-"] if hints is not None else []),
                         data=hints, **kwargs)

    def submit(self, report, *args, **kwargs):
        return self.call("ontology", "submit-review", "-", *self.source, *args, data=report, **kwargs)

    def queue(self, *args, **kwargs):
        return self.call("ontology", "review-queue", *self.source, *args, **kwargs)

    def test_exact_semantic_and_conflicting_clauses_keep_every_pin_and_question(self):
        first = "Scope: Orders\nOrders must ship within 2 days."
        self.write("a.md", first + "\nAcceptance: What happens at the limit?")
        self.write("b.md", first)
        self.write("c.md", "Scope: Orders\nOrders shall be dispatched within 48 hours.")
        self.write("d.md", "Scope: Orders\nOrders must ship within 3 days.")
        self.write("e.md", "Scope: Orders\nOrders must not ship within 2 days.")
        before = self.database.read_bytes()
        report = self.report()
        self.assertEqual(report, self.report())
        self.assertEqual(report["counts"]["priorities"], {"P0": 3})
        self.assertTrue(all(q["expected"] is None for r in report["candidates"].values()
                            for q in r["candidate"]["questions"]))
        self.assertEqual({r["signal"] for r in report["comparisons"]}, {"different_values", "opposite_obligations"})
        group = report["groups"][0]
        self.assertEqual(group["kind"], "normalized_equivalence")
        self.assertEqual(len(group["members"]), 3)
        self.assertEqual(len({report["candidates"][i]["candidate"]["rule"]["citation"]["source"]
                              for i in group["members"]}), 3)
        self.assertEqual(before, self.database.read_bytes())

    def test_cross_page_repetitions_are_never_an_implicit_business_rule(self):
        self.write("notes.txt", "需要进行复核。\n" * 61)
        self.write("other.md", "需要进行复核。\n")
        r = self.report()
        self.assertEqual(r["counts"]["categories"], {"uncertain": 62})
        self.assertEqual(r["counts"]["priorities"], {"P2": 2})
        self.assertEqual(r["groups"][0]["kind"], "repeated_wording")
        self.assertEqual(len(r["groups"][0]["members"]), 61)
        discovered = self.call("ontology", "discover", *self.source, "--limit", 100)["candidates"]
        self.assertEqual([item["candidate"] for item in r["candidates"].values()], discovered)
        self.assertCountEqual([i for group in r["groups"] for i in group["members"]], r["candidates"])

    def test_chinese_time_windows_and_prohibitions(self):
        self.write("policy.md", "订单必须在 2 天内发货。\n订单须在 48 小时内完成发货。\n订单不得在 2 天内发货。")
        r = self.report()
        self.assertEqual(r["counts"]["groups"], 2)
        self.assertEqual(r["counts"]["comparisons"], {"possible_conflict": 1})
        self.assertEqual(r["comparisons"][0]["signal"], "opposite_obligations")

    def test_context_and_exception_changes_do_not_merge_or_create_false_conflicts(self):
        self.write("one.md", "Scope: Orders\nRule: Orders must ship within 2 days.\nException: Frozen items.")
        self.write("two.md", "Scope: Orders\nRule: Orders must ship within 2 days.")
        self.write("three.md", "Scope: Draft orders\nRule: Orders must not ship within 2 days.")
        self.write("four.md", "Scope: Orders\nRule: If on hold, orders must not ship within 2 days.")
        base = self.report()
        a, b, c, d = base["candidates"]
        for report in [base, self.report(analysis(base, pairs=[pair(a, b), pair(b, c), pair(b, d)]))]:
            self.assertEqual(report["counts"]["groups"], 4)
            self.assertNotIn("P0", report["counts"]["priorities"])
            self.assertIn("check_scope", report["counts"]["comparisons"])

    def test_history_opinion_and_draft_context_override_normative_language(self):
        self.write("old.md", '---\nstatus: "historical"\n---\nOrders must not ship.')
        self.write("draft.md", "---\nstatus: draft\n---\nOrders must not ship.")
        self.write("current.md", "# SOP 2021\nOrders must ship.")
        self.write("ideas.md", "# Personal opinions\nOrders must not ship.")
        self.write("ideas-zh.md", "我认为订单必须发货。")
        self.write("old-zh.md", "# 旧版规则\n订单不得发货。")
        base = self.report()
        self.assertEqual(base["counts"]["categories"], {"historical": 2, "opinion": 2, "business": 1, "uncertain": 1})
        self.assertNotIn("P0", base["counts"]["priorities"])
        rows = {r["candidate"]["rule"]["citation"]["source"]: r for r in base["candidates"].values()}
        old = rows["old.md"]
        self.assertEqual(old["classification_source"]["citation"]["locator"], "L2")
        self.assertEqual(rows["current.md"]["category"], "business")
        self.assertEqual(rows["draft.md"]["basis"], "unconfirmed_document")
        key = old["candidate"]["candidate_id"]
        revised = self.report(analysis(base, labels=[dict(candidate_id=key, category="business", reason="Looks current")]))
        self.assertEqual(revised["candidates"][key]["category"], "historical")
        self.assertEqual(revised["candidates"][key]["agent_label"]["category"], "business")

    def test_boundaries_signs_and_unrelated_actions(self):
        self.write("sizes.md", "Scope: Boxes\nRule: Boxes must weigh at most 10 kg.\n"
                               "Rule: Boxes must weigh at least 12 kg.\nRule: Boxes must cost at most 10 USD.")
        report = self.report()
        self.assertEqual(report["counts"]["groups"], 3)
        comparison, = report["comparisons"]
        self.assertEqual(comparison["signal"], "different_bounds")

    def test_agent_equivalence_requires_all_pairs_and_respects_numeric_and_polarity_guards(self):
        self.write("checks.md", "Scope: Receipts\nRule: Receipts must name a buyer.\n"
                                "Rule: Receipts must identify the purchaser.\nRule: Receipts must show customer name.\n"
                                "Rule: Receipts must list 2 buyers.\nRule: Receipts must not name a buyer.")
        raw = self.report()
        a, b, c, d, e = raw["candidates"]
        partial = self.report(analysis(raw, pairs=[pair(a, b), pair(b, c), pair(a, d), pair(a, e)]))
        self.assertEqual(partial["counts"]["grouping"].get("agent_equivalence"), 1)
        self.assertEqual(max(len(g["members"]) for g in partial["groups"]), 2)
        self.assertIn("possible_conflict", partial["counts"]["comparisons"])
        complete = self.report(analysis(raw, pairs=[pair(a, b), pair(b, c), pair(a, c)]))
        merged, = [g for g in complete["groups"] if g["kind"] == "agent_equivalence"]
        self.assertCountEqual(merged["members"], [a, b, c])
        self.assertEqual(len(merged["agent_links"]), 3)
        self.assertEqual(merged["priority"], "P0")

    def test_agent_links_cannot_erase_embedded_conditions_units_or_existing_conflicts(self):
        self.write("checks.md", "Scope: Vendors\nRule: Vendors must notify if overdue.\n"
                                "Rule: Vendors must notify if paid.\nRule: Vendors must weigh 2 kg.\n"
                                "Rule: Vendors must weigh 2 lb.\nRule: Vendors must never notify if overdue.")
        report = self.report()
        a, b, c, d, e = report["candidates"]
        result = self.report(analysis(report, labels=[dict(candidate_id=e, category="opinion", reason="Unclear")],
                                      pairs=[pair(a, b), pair(c, d), pair(a, e)]))
        self.assertEqual(result["counts"]["groups"], 5)
        self.assertEqual(result["counts"]["priorities"]["P0"], 2)

    def test_lexical_overlap_is_not_equivalence(self):
        self.write("one.md", "Scope: Vendors\nVendors must provide invoices and receipt copies to team leads.\n"
                             "Vendors must provide invoices and receipt copies to team owners.")
        report = self.report()
        self.assertEqual(report["counts"]["grouping"], {"single": 2})
        self.assertEqual(report["counts"]["comparisons"], {"related": 1})

    def test_manual_rationale_cannot_bind_another_corpus_or_smuggle_answers(self):
        path = self.write("checks.md", "Reviewers should be present.\nReviewers must attend.")
        report = self.report()
        a, b = report["candidates"]
        label = dict(candidate_id=a, category="business", reason="The handbook treats attendance as mandatory.")
        hints = analysis(report, labels=[label], pairs=[pair(a, b, "conflict")])
        annotated = self.report(hints)
        self.assertEqual(annotated["candidates"][a]["inferred_category"], "uncertain")
        self.assertEqual(annotated["counts"]["priorities"], {"P0": 2})
        for change in (dict(labels=[label, label]), dict(labels=[dict(label, reason=" ")]),
                       dict(pairs=[pair(a, b), pair(b, a)]), dict(pairs=[pair(a, a)]),
                       dict(labels=[dict(label, candidate_id="0"*64)]), dict(expected="passed")):
            self.report(dict(hints, **change), error="invalid_data")
        self.submit(annotated)
        self.assertEqual(self.queue()["candidates"][a]["agent_label"], label)
        path.write_text("Reviewers must attend.")
        self.report(hints, error="workspace_error")
        self.queue(error="workspace_error")

    def test_submit_reopen_page_filter_and_registration_handoff(self):
        self.write("a.md", "Orders must ship.\nOrders must not ship.\n# Opinions\nWe should wait.")
        report = self.report()
        before = self.database.read_bytes()
        self.assertTrue(self.submit(report, "--dry-run")["dry_run"])
        self.assertEqual(before, self.database.read_bytes())
        first = self.submit(report)
        self.assertFalse(first["already_submitted"])
        self.assertTrue(self.submit(report)["already_submitted"])
        self.assertEqual((first["approved"], first["registered"]), (0, 0))
        page = self.queue("--priority", "P0", "--limit", 1)
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(len(page["candidates"]), 2)  # the other side remains visible across page boundaries
        self.assertEqual(len(page["comparisons"]), 1)
        last = self.queue("--priority", "P0", "--limit", 1, "--offset", 1)
        self.assertIsNone(last["next_offset"])
        key = page["groups"][0]["members"][0]
        one = self.queue("--queue-id", first["queue_id"], "--candidate", key)
        self.assertEqual(one["candidates"], [report["candidates"][key]["candidate"]])
        result = self.call("ontology", "register", "-", *self.source, "--candidate", key,
                           "--reason", "Review before registration", "--dry-run", data=one)
        self.assertTrue(result["dry_run"])
        self.call("ontology", "register", "-", *self.source, "--candidate", key,
                  "--reason", "No piped approval", data=one, error="approval_required")
        self.assertEqual(self.call("ontology", "registrations")["items"], [])
        self.assertEqual(self.call("ontology", "releases")["items"], [])
        self.assertEqual(self.call("repair", "history")["items"], [])
        self.assertEqual(self.call("ontology", "show")["relations"], 0)
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM ontology_requirement_queues").fetchone()[0], 1)

    def test_tamper_stale_and_workspace_isolation(self):
        self.write("one.md", "Vendors must respond.")
        report = self.report()
        before = self.database.read_bytes()
        for key in ("groups", "candidates", "counts"):
            damaged = deepcopy(report)
            damaged[key] = []
            self.submit(damaged, error="workspace_error")
        self.assertEqual(before, self.database.read_bytes())
        self.call("ontology", "create", "other")
        self.submit(report, workspace="other", error="workspace_error")
        self.submit(report)
        self.queue(workspace="other", error="workspace_error")
        self.write("another.md", "New requirement.")
        self.queue(error="workspace_error")
        self.submit(report, error="workspace_error")

    def test_empty_corpus_is_explicit_and_cannot_be_submitted(self):
        self.assertEqual(self.report()["state"], "no_candidates")
        self.submit(self.report(), error="invalid_data")
        self.queue(error="workspace_error")

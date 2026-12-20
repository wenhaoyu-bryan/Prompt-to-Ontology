"""Releases pin the input graph and human expectations independently of future rules."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import sqlite3
from unittest.mock import patch

from p2o.cli import main
from p2o.ontology import rule_publish
from p2o.ontology.store import Ontology
from p2o.workspace import ApprovalRequired

if __package__:
    from .test_ontology_repair import RepairFixture, decision, edge, note
else:
    from test_ontology_repair import RepairFixture, decision, edge, note


class Terminal(StringIO):
    def isatty(self):
        return True


class ReleaseFixture(RepairFixture):
    def setUp(self):
        super().setUp()
        path = [{"link": "CITES"}]
        self.base = self.setup_notes(
            decision("linked", {"path": path, "select": "exists"}),
            decision("ready", {"path": path, "property": "open"}),
            decision("other", {"path": path, "property": "open"}),
            facts=[note(str(i), open=True) for i in range(3)])
        self.choose("ready")

    def choose(self, name):
        selection = self.call("repair", "select", "-", data=self.raw(edge("a", "0", "1"), edge("b", "0", "2")))
        report = self.call("repair", "compare", "-", "--all-pending", "--decision", name, data=selection)
        group, = report["groups"]
        self.options = {o["kind"]: o for o in group["options"]}
        self.comparison, self.selection, self.answers = [self.home / f"{p}.json" for p in ("report", "selection", "key")]
        self.comparison.write_text(json.dumps(report))
        self.selection.write_text(json.dumps(selection))
        sheet = self.call("repair", "test", self.comparison, "--selection", self.selection)
        # Independent requirement. A veto fails, incomplete approvals remain unknown.
        for case in sheet["items"]:
            values = case["inputs"]["values"]
            case["expected"] = "failed" if False in values else "unknown" if not values or None in values else "passed"
        self.answers.write_text(json.dumps(sheet))
        self.args = ["repair", "publish", self.comparison, "--selection", self.selection, "--answers", self.answers,
                     "--option", self.options["all_match"]["option_id"], "--reviewer", "fixture", "--reason", "Veto"]

    def terminal(self, args, review, *, error=None, cancel=False, on_confirm=None):
        options = [*map(str, args), "--workspace", "demo", "--json"]
        if args[0] == "repair":
            options.extend(["--source-root", str(self.root)])
        phrase = "publish " + review["release_id"][:12]
        out, err = StringIO(), Terminal()
        text = Terminal(("" if cancel else phrase) + "\n")
        if on_confirm:
            def answer():
                on_confirm()
                return phrase + "\n"
            text.readline = answer
        with patch("sys.stdin", text), redirect_stdout(out), redirect_stderr(err):
            status = main(options)
        self.assertIn(phrase, err.getvalue())
        if error:
            self.assertNotEqual(status, 0)
            self.assertIn(error, err.getvalue())
            self.assertEqual(out.getvalue(), "")
            return
        self.assertEqual(status, 0, err.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual(result["release_id"], review["release_id"])
        self.assertFalse(result["dry_run"])
        return result

    def publish(self):
        before = self.database.read_bytes()
        review = self.call(*self.args, "--dry-run")
        self.assertTrue(review["dry_run"])
        self.assertEqual(self.database.read_bytes(), before)
        return self.terminal(self.args, review)

    def edit(self):
        good = deepcopy(self.options["all_match"]["changes"])
        good["decisions"][0]["policy"]["rules"][0]["id"] = "renamed"
        return good


class ReleaseTests(ReleaseFixture):
    def test_publish_reopen_and_replay_without_source_or_generator(self):
        self.assertEqual(self.call("ontology", "regress")["status"], "no_tests")
        self.assertEqual(self.call("ontology", "releases")["items"], [])
        result = self.publish()
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["original"]["bindings"]["v"]["property"], "open")
        self.assertEqual(result["definition"]["bindings"]["v"]["select"]["mode"], "all")
        self.assertEqual(result["origin"]["counts"]["pending"], 2)
        self.assertFalse(result["evidence_approved"])
        self.assertEqual(result["regression"]["checked"], 8)
        self.assertEqual(result["regression"]["uncovered_decisions"], ["linked", "other"])
        self.assertEqual(self.call("ontology", "show")["rule_release"]["release_id"], result["release_id"])
        self.assertEqual(result["active_impact"]["status_changed"], 0)
        self.assertEqual(self.call("ontology", "show")["relations"], 0)
        self.assertEqual(self.call("repair", "history")["items"], [])
        self.assertEqual(self.call("repair", "history", "--rules")["items"], [])
        for path in (self.answers, self.selection, self.comparison, self.root / "log.jsonl"):
            path.unlink()
        # Even a missing subject in the active population cannot silently drop an old test.
        self.call("ontology", "apply", "-", "--expect-revision", result["revision"],
                  data={"remove_facts": [{"type": "Note", "id": "0"}]})
        with patch("p2o.ontology.rule_cases.trials", side_effect=AssertionError):
            for flags in [[], ["--version", "1"]]:
                report = self.call("ontology", "regress", *flags)
                self.assertEqual((report["status"], report["checked"]), ("passed", 8))
        release = self.call("ontology", "releases", "--version", "1")
        self.assertEqual(release["questions"], result["questions"])
        self.assertEqual(release["reviewer"], "fixture")
        self.assertEqual(len(release["questions"]), 8)
        self.assertFalse(any("verdicts" in q or "delta" in q for q in release["questions"]))
        self.assertNotIn("suite", release)
        self.call("ontology", "regress", "--version", "2", error="workspace_error")
        self.call("ontology", "create", "isolated")
        self.assertEqual(self.call("ontology", "regress", workspace="isolated")["checked"], 0)

    def test_regression_detects_a_new_pass_with_no_change_on_live_subjects(self):
        result = self.publish()
        before = self.database.read_bytes()
        bad = self.options["any_match"]["changes"]
        preview = self.call("ontology", "apply", "-", "--dry-run", data=bad)
        tests = preview["regression"]
        self.assertEqual(tests["status"], "failed")
        self.assertEqual(tests["checked"], 8)
        mixed, = [row for row in tests["failures"] if row["scenario"] == "mixed"]
        self.assertEqual((mixed["version"], mixed["expected"], mixed["actual"]), (1, "failed", "passed"))
        impact = self.call("ontology", "impact", "-", data=bad)
        self.assertEqual(impact["summary"]["status_changed"], 0)
        self.assertEqual(impact["regression"], tests)
        for flags in (["regress", "-"], ["publish", "-", "--reason", "Bad", "--dry-run"],
                      ["apply", "-", "--expect-revision", result["revision"]]):
            self.call("ontology", *flags, data=bad, error="acceptance_failed")
        self.call("ontology", "rollback", "--revision", self.base["revision"], "--expect-revision",
                  result["revision"], error="acceptance_failed")
        self.assertEqual(self.database.read_bytes(), before)

    def test_no_bypass_by_removal_or_direct_write_even_on_a_passing_edit(self):
        result = self.publish()
        revision = result["revision"]
        for edits in ({"remove_decisions": ["ready"]},
                      {"remove_decisions": ["ready"], "decisions": [dict(self.edit()["decisions"][0], name="new")]}):
            report = self.call("ontology", "apply", "-", "--dry-run", data=edits)["regression"]
            self.assertEqual(report["failed"], 8)
            self.assertEqual(report["failures"][0]["reason"], "decision_removed")
            self.call("ontology", "apply", "-", "--expect-revision", revision, data=edits, error="acceptance_failed")
        self.call("ontology", "apply", "-", "--expect-revision", revision, data=self.edit(), error="approval_required")
        self.assertEqual(self.call("ontology", "show")["revision"], revision)
        self.call("ontology", "publish", "-", "--reason", "Mixed", "--dry-run", error="invalid_data",
                  data={**self.edit(), "facts": [note("extra")]})
        self.call("ontology", "publish", "-", "--reason", "No edits", "--dry-run", error="invalid_data",
                  data=self.options["all_match"]["changes"])

    def test_new_version_inherits_cases_and_old_version_runs_its_own_rules(self):
        first = self.publish()
        path = self.home / "update.json"
        path.write_text(json.dumps(self.edit()))
        args = ["ontology", "publish", path, "--reason", "Clarify the veto"]
        preview = self.call(*args, "--dry-run")
        second = self.terminal(args, preview)
        self.assertEqual(second["previous_release_id"], first["release_id"])
        self.assertEqual(second["added_questions"], 0)
        self.assertEqual(second["regression"]["passed"], 8)
        self.assertEqual(self.call("ontology", "regress", "--version", "1")["revision"], first["revision"])
        self.assertEqual(self.call("ontology", "regress")["revision"], second["revision"])
        self.assertEqual([x["version"] for x in self.call("ontology", "releases")["items"]], [2, 1])
        self.call("ontology", "rollback", "--revision", first["revision"], "--expect-revision", second["revision"],
                  error="approval_required")
        self.call("ontology", "regress", "-", data=self.options["any_match"]["changes"], error="acceptance_failed")

    def test_add_another_suite_keep_both_and_recheck_options(self):
        self.publish()
        self.choose("other")
        self.assertTrue(all(o["regression"]["passed"] == 8 for o in self.options.values()))
        second = self.publish()
        self.assertEqual(second["regression"]["checked"], 16)
        self.assertEqual(second["regression"]["covered_decisions"], ["other", "ready"])
        self.assertEqual(self.call("ontology", "regress", "--version", "1")["checked"], 8)
        self.assertEqual(self.call("ontology", "regress", "--version", "2")["checked"], 16)
        bad = self.call("ontology", "impact", "-", data={"remove_decisions": ["ready", "other"]})
        self.assertEqual(bad["regression"]["failed"], 16)

    def test_no_approval_by_pipe_or_empty_confirmation_and_recheck_after_prompt(self):
        before = self.database.read_bytes()
        preview = self.call(*self.args, "--dry-run")
        self.call(*self.args, error="approval_required")
        self.terminal(self.args, preview, error="approval_required", cancel=True)

        def change_key():
            key = json.loads(self.answers.read_text())
            key["items"][0]["expected"] = "passed"
            self.answers.write_text(json.dumps(key))

        self.terminal(self.args, preview, error="acceptance_failed", on_confirm=change_key)
        self.assertEqual(self.database.read_bytes(), before)
        self.call(*self.args, "--dry-run", error="acceptance_failed")
        self.call("ontology", "publish", "-", "--reason", "No tests", "--dry-run", error="approval_required",
                  data=self.edit())

    def test_reject_partial_or_edited_cases_and_stale_selection(self):
        before = self.database.read_bytes()
        valid = self.answers.read_text()
        for patching in ({"expected": None}, {"scenario": "changed"}, {"question_id": "different"}):
            changed = json.loads(valid)
            changed["items"][0].update(patching)
            self.answers.write_text(json.dumps(changed))
            self.call(*self.args, "--dry-run", error="invalid_data")
        self.answers.write_text(valid)
        self.assertEqual(self.database.read_bytes(), before)
        self.publish()
        self.call(*self.args, "--dry-run", error="workspace_error")

    def require_unique(self):
        sheet = json.loads(self.answers.read_text())
        for case in sheet["items"]:
            if case["inputs"]["paths"] != 1:
                case["expected"] = "unknown"
        self.answers.write_text(json.dumps(sheet))
        self.args[self.args.index("--option") + 1] = self.options["keep"]["option_id"]

    def test_keep_also_pins_a_suite_and_invalidates_the_old_review(self):
        self.require_unique()
        result = self.publish()
        self.assertEqual(result["revision"], self.base["revision"])
        self.assertEqual(result["regression"]["passed"], 8)
        self.call(*self.args, "--dry-run", error="workspace_error")
        self.choose("ready")
        self.assertEqual(self.options["keep"]["regression"]["status"], "passed")
        self.assertEqual(self.options["any_match"]["regression"]["status"], "failed")
        self.call("repair", "test", self.comparison, "--selection", self.selection, "--answers", self.answers,
                  "--option", self.options["all_match"]["option_id"], error="acceptance_failed")
        self.call(*self.args, "--dry-run", error="acceptance_failed")

    def test_same_rule_accumulates_different_inputs_across_versions(self):
        self.require_unique()
        first = self.publish()
        self.call("ontology", "apply", "-", "--expect-revision", first["revision"], data={"facts": [note("1", open=False)]})
        self.choose("ready")
        self.require_unique()
        second = self.publish()
        self.assertEqual(second["regression"]["checked"], 16)
        self.assertEqual(second["regression"]["covered_decisions"], ["ready"])
        self.assertEqual(second["added_questions"], 8)
        self.assertNotEqual(first["base_snapshot_id"], second["base_snapshot_id"])
        impact = self.call("ontology", "impact", "-", data=self.options["any_match"]["changes"])
        self.assertEqual({r["version"] for r in impact["regression"]["failures"]}, {1, 2})

    def test_schema_change_cannot_make_multi_path_cases_impossible(self):
        result = self.publish()
        schema = self.call("schema", "show")["schema"]
        schema["link_types"][0]["cardinality"] = "MANY_TO_ONE"
        tests = self.call("schema", "apply", "-", "--dry-run", data=schema)["regression"]
        self.assertEqual(tests["checked"], 8)
        self.assertEqual(tests["failed"], 5)
        self.assertEqual({f["reason"] for f in tests["failures"]}, {"cannot_evaluate_fixture"})
        self.call("schema", "apply", "-", "--expect-revision", result["revision"], data=schema,
                  error="acceptance_failed")
        self.assertEqual(self.call("ontology", "show")["revision"], result["revision"])

    def test_facts_can_change_and_roll_back_without_losing_the_published_suite(self):
        result = self.publish()
        edit = self.call("ontology", "apply", "-", data={"facts": [note("extra")]})
        restored = self.call("ontology", "rollback", "--revision", result["revision"],
                             "--expect-revision", edit["revision"])
        self.assertEqual(restored["regression"]["passed"], 8)
        self.assertEqual(self.call("ontology", "show")["rule_release"]["version"], 1)

    def test_stale_edit_confirmation_and_atomic_rollback_on_receipt_failure(self):
        with patch("p2o.ontology.rule_history.append", side_effect=sqlite3.IntegrityError):
            preview = self.call(*self.args, "--dry-run")
            self.terminal(self.args, preview, error="source_unavailable")
        self.assertEqual(self.call("ontology", "releases")["items"], [])
        self.assertEqual(self.call("ontology", "show")["revision"], self.base["revision"])
        self.publish()
        db = Ontology("demo")
        preview = rule_publish.from_edit(db, self.edit(), reason="Rename", reviewer="Reviewer")
        self.call("ontology", "apply", "-", data={"facts": [note("extra")]})
        with self.assertRaises(ApprovalRequired):
            rule_publish.from_edit(db, self.edit(), reason="Rename", reviewer="Reviewer",
                                   confirmed_id=preview["release_id"])
        self.assertEqual(len(self.call("ontology", "releases")["items"]), 1)

    def test_detect_damaged_or_missing_receipts_without_falling_back_to_no_tests(self):
        self.publish()
        for sql in ("UPDATE ontology_rule_releases SET payload='{}'", "DELETE FROM ontology_rule_releases",
                    "DROP TABLE ontology_rule_releases"):
            with sqlite3.connect(self.database) as conn:
                conn.execute(sql)
            self.call("ontology", "regress", error="workspace_error")
            self.call("ontology", "apply", "-", "--dry-run", data=self.edit(), error="workspace_error")

"""A coding agent can change the two decision policies without importing package code."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o import cli
from p2o.declarative import FILENAME, FORMAT
from p2o.workspace import Workspace
from retail_returns import lookup


DATA = Path(__file__).resolve().parents[2] / "sample-data"
WHEN = "2026-12-06T12:00:00Z"
AT = "2026-12-14T06:00:00Z"


def leaf(field, op, value):
    return {"field": field, "op": op, "value": value}


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


class DeclarativeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"P2O_HOME": str(root / "state")}))
        self.shop = root / "retail-returns"
        self.repo = root / "release-readiness"
        for path in (self.shop, self.repo):
            shutil.copytree(DATA / path.name, path)
        self.capture = json.loads((self.repo / "evidence.json").read_bytes())
        self.sha = self.capture["commit"]

    def call(self, *args, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            actual = cli.main([*map(str, args), "--json"])
        self.assertEqual(actual, code, (args, out.getvalue(), err.getvalue()))
        self.assertFalse((out if code else err).getvalue())
        return json.loads((err if code else out).getvalue())

    def example(self, directory, value):
        source = DATA / "rule-examples" / f"{directory.name}.json"
        doc = json.loads(source.read_bytes())
        doc["rules"][0]["require"]["value"] = value
        write(directory / FILENAME, doc)
        return doc

    def returns(self, *options, workspace=None, code=0):
        source = ["--workspace", workspace] if workspace else ["--data", self.shop]
        result = self.call("check", "return-eligibility", *source, "--at", WHEN,
                           "--line", "LINE-A", "--line", "LINE-B", "--line", "LINE-C", "--line", "LINE-D2",
                           *options, code=code)
        return result["error"] if code else result["decisions"]

    def release(self, *options, installed=False):
        source = ["--workspace", "repo"] if installed else ["--data", self.repo]
        return self.call("check", "release-readiness", *source, "--commit", self.sha,
                         "--at", AT, *options)["decisions"][0]

    def test_cli_vocabulary_is_scoped_and_offline(self):
        with patch("subprocess.run", side_effect=AssertionError("offline")):
            for capability, key, excluded in (("return-eligibility", "elapsed_days", "ci_attempt"),
                                              ("release-readiness", "ci_attempt", "sku")):
                fields = self.call("rules", "describe", capability)
                self.assertEqual((fields["file"], fields["format"]), (FILENAME, FORMAT))
                self.assertIn("lte", fields["fields"][key]["operators"])
                self.assertNotIn(excluded, fields["fields"])
                self.assertIn("require", fields["syntax"]["document"]["rules"][0])

    def test_preview_uses_same_facts_as_install_without_writing_or_reading_answers(self):
        proposal = DATA / "rule-examples" / "retail-returns.json"
        valid = self.call("rules", "validate", "return-eligibility", proposal)
        self.assertEqual(valid["rule_ids"], ["lamp_limit"])
        # A preview compares actual decisions, even when the test oracle cannot be read.
        (self.shop / "gold.json").write_text("invalid")
        before = {p: p.read_bytes() for p in self.shop.iterdir() if p.is_file()}
        result = self.call("rules", "preview", self.shop, "--rules", proposal)
        self.assertEqual((result["compared"], result["status_changed"]), (5, 1))
        self.assertEqual(valid["sha256"], result["rules_sha256"])
        a, b, c, _, d2 = result["cases"]
        self.assertEqual((a["question_id"], a["subject_id"]), ("RET-Q01", "LINE-A"))
        self.assertEqual((a["before"]["status"], a["after"]["status"]), ("eligible", "ineligible"))
        self.assertEqual(a["before"]["evidence"], a["after"]["evidence"])
        self.assertEqual(a["after"]["rule_evaluation"]["sha256"], valid["sha256"])
        self.assertNotEqual(a["before"]["snapshot_id"], a["after"]["snapshot_id"])
        self.assertEqual(b["changes"], ["failed_rules"])
        self.assertEqual(c["after"]["status"], "unknown")
        self.assertEqual(c["changes"], [])
        self.assertEqual(d2["after"]["reason_code"], "final_sale")
        self.assertEqual(before, {p: p.read_bytes() for p in self.shop.iterdir() if p.is_file()})
        self.assertFalse(Path(os.environ["P2O_HOME"]).exists())
        shutil.copyfile(proposal, self.shop / FILENAME)
        self.assertEqual(self.returns()[0], a["after"])

    def test_preview_without_examples_compares_existing_and_candidate_rules(self):
        for name in ("questions.json", "gold.json", "rules.json"):
            (self.shop / name).unlink()
        strict = self.example(self.shop, 14)
        strict["rules"][0]["require"]["value"] = 21
        proposal = self.shop.parent / "candidate.json"
        write(proposal, strict)
        args = ("rules", "preview", self.shop, "--rules", proposal)
        for flags in ([], ["--line", "LINE-A"], ["--at", WHEN]):
            self.assertEqual(self.call(*args, *flags, code=2)["error"]["code"], "invalid_request")
        result = self.call(*args, "--line", "LINE-A", "--line", "LINE-C", "--at", WHEN)
        a, c = result["cases"]
        self.assertEqual((a["before"]["status"], a["after"]["status"]), ("ineligible", "eligible"))
        self.assertEqual(c["after"]["missing_evidence"], ["delivery_event"])
        self.assertEqual(self.returns()[0], a["before"])
        self.assertEqual(self.call(*args, "--line", "LINE-A", "--line", "absent", "--at", WHEN,
                                   code=3)["error"]["code"], "subject_not_found")

    def test_preview_release_from_before_publication_keeps_the_real_run(self):
        proposal = DATA / "rule-examples" / "release-readiness.json"
        args = ("rules", "preview", self.repo, "--rules", proposal)
        old = self.call(*args)["cases"][0]
        self.assertEqual(old["changes"], ["failed_rules"])
        self.assertEqual(old["after"]["reason_code"], "version_already_released")
        shutil.copyfile(proposal.with_name("evidence-before-v0.5.0.json"), self.repo / "evidence.json")
        with patch("subprocess.run", side_effect=AssertionError("offline")):
            result = self.call(*args)
        row, = result["cases"]
        self.assertEqual(row["before"]["status"], "ready")
        self.assertEqual(row["after"]["reason_code"], "rule_failed:minimum_checks")
        self.assertEqual(row["before"]["evidence"], row["after"]["evidence"])
        self.assertEqual(row["after"]["evidence"]["run"]["id"], 49340935671)
        relaxed = self.shop.parent / "relaxed.json"
        doc = json.loads(proposal.read_bytes())
        doc["rules"][0]["require"]["value"] = 4
        write(relaxed, doc)
        ready = self.call("rules", "preview", self.repo, "--rules", relaxed)
        self.assertEqual(ready["cases"][0]["after"]["status"], "ready")
        self.assertEqual(self.call(*args, "--line", "LINE-A", code=2)["error"]["code"], "invalid_request")

    def test_validate_and_preview_reject_invalid_or_missing_proposals(self):
        proposal = self.shop.parent / "candidate.json"
        check = ("rules", "validate", "return-eligibility", proposal)
        preview = ("rules", "preview", self.shop, "--rules", proposal)
        for args in (check, preview):
            self.assertEqual(self.call(*args, code=3)["error"]["code"], "source_unavailable")
        for doc in ({"id": "a", "require": leaf("ci_attempt", "lte", 1)},
                    {"id": "a", "when": None, "require": leaf("elapsed_days", "lt", 14)}):
            write(proposal, {"format": FORMAT, "rules": [doc]})
            for args in (check, preview):
                self.assertEqual(self.call(*args, code=3)["error"]["code"], "invalid_data")
        self.assertFalse(Path(os.environ["P2O_HOME"]).exists())

    def test_retail_rule_changes_only_limit_and_preserves_evidence_and_safeguards(self):
        baseline = self.returns()
        self.assertNotIn("rule_evaluation", baseline[0])
        self.example(self.shop, 14)
        a, b, c, d = self.returns()
        self.assertEqual((a["status"], a["reason_code"]), ("ineligible", "rule_failed:lamp_limit"))
        self.assertEqual(a["failed_requirements"], ["rule:lamp_limit"])
        self.assertIsNone(a["web_path"])
        self.assertEqual(a["evidence"], baseline[0]["evidence"])
        self.assertEqual(a["rule_evaluation"]["results"][0]["facts"], {"sku": "LT-001", "elapsed_days": 20})
        self.assertEqual(b["reason_code"], "outside_window")
        self.assertEqual((c["status"], c["reason_code"], c["missing_evidence"]),
                         ("unknown", "missing_delivery", ["delivery_event"]))
        self.assertEqual(c["rule_evaluation"]["results"][0]["outcome"], "unknown")
        self.assertEqual(d["reason_code"], "final_sale")
        self.assertEqual(d["rule_evaluation"]["results"][0]["outcome"], "skipped")
        self.example(self.shop, 20)
        inclusive = self.returns()[0]
        self.assertEqual(inclusive["status"], "eligible")
        self.example(self.shop, 21)
        relaxed = self.returns()
        self.assertEqual([row["status"] for row in relaxed], [row["status"] for row in baseline])
        self.assertNotEqual(a["snapshot_id"], relaxed[0]["snapshot_id"])
        self.assertNotEqual(inclusive["snapshot_id"], relaxed[0]["snapshot_id"])
        self.assertEqual(self.returns("--snapshot-id", a["snapshot_id"], "--evaluation-version",
                                      a["evaluation_version"], code=3)["code"], "snapshot_unavailable")

    def test_policy_files_can_extend_a_window_but_an_extra_condition_cannot_waive_it(self):
        self.example(self.shop, 21)
        _, before, missing, _ = self.returns()
        self.assertEqual(before["reason_code"], "outside_window")
        path = self.shop / "policies.json"
        policy = json.loads(path.read_bytes())
        policy["versions"][1]["return_window_days"] = 21
        write(path, policy)
        _, after, still_missing, _ = self.returns()
        self.assertEqual(after["status"], "eligible")
        self.assertEqual(after["deadline_at"], "2026-12-07T12:00:00Z")
        self.assertEqual(before["evidence"]["delivery"], after["evidence"]["delivery"])
        self.assertEqual(missing["status"], "unknown")
        self.assertEqual(still_missing["reason_code"], "missing_delivery")

    def test_accepted_revision_and_historical_pins_keep_their_rules_on_indexed_reads(self):
        self.enterContext(patch.object(lookup, "MIN_CHARS", 0))
        original = self.call("package", "install", self.shop, "--workspace", "alpha")
        self.call("package", "install", self.shop, "--workspace", "beta")
        doc = self.example(self.shop, 14)
        for action in (("test", self.shop), ("replace", self.shop, "--workspace", "alpha")):
            err = self.call("package", *action, code=4)["error"]
            self.assertEqual(err["code"], "acceptance_failed")
            self.assertEqual([item["order_line_id"] for item in err["failures"]], ["LINE-A"])
        self.assertEqual(self.returns(workspace="alpha")[0]["snapshot_id"], original["snapshot_id"])
        # Deliberately approve this one expectation after inspecting the changed line.
        path = self.shop / "gold.json"
        gold = json.loads(path.read_bytes())
        gold["answers"][0]["lines"][0].update(status="ineligible", reason_code="rule_failed:lamp_limit")
        write(path, gold)
        strict = self.call("package", "replace", self.shop, "--workspace", "alpha")
        first = self.returns(workspace="alpha")
        self.assertEqual(first[0]["status"], "ineligible")
        self.assertEqual(self.returns(workspace="beta")[0]["status"], "eligible")
        self.assertEqual(strict["decision_rules"], doc)
        self.assertEqual(strict["tests"]["asserted"], 5)
        self.example(self.shop, 21)
        shutil.copyfile(DATA / self.shop.name / "gold.json", path)
        current = self.call("package", "replace", self.shop, "--workspace", "alpha")
        self.assertNotEqual(current["snapshot_id"], strict["snapshot_id"])
        shutil.rmtree(self.shop)
        self.assertEqual(self.returns(workspace="alpha")[0]["status"], "eligible")
        pinned = self.returns("--snapshot-id", strict["snapshot_id"], "--evaluation-version",
                              strict["evaluation_version"], workspace="alpha")
        self.assertEqual(first, pinned)
        self.call("package", "rollback", "--workspace", "alpha", "--revision", strict["revision"])
        self.assertEqual(self.returns(workspace="alpha"), first)
        self.assertEqual(self.call("package", "test", "--workspace", "alpha")["tests"], strict["tests"])

    def test_release_minimum_checks_with_a_real_capture_and_a_hypothetical_new_version(self):
        self.example(self.repo, 5)
        actual = self.release()
        self.assertEqual(actual["reason_code"], "version_already_released")
        self.assertEqual(actual["failed_requirements"], ["unused_version", "rule:minimum_checks"])
        self.call("package", "test", self.repo, code=4)
        # Only this temporary fixture has a new version. The policy edits below leave its facts unchanged.
        self.capture["versions"] = dict.fromkeys(self.capture["versions"], "0.4.2")
        write(self.repo / "evidence.json", self.capture)
        checked = self.release()
        self.assertEqual((checked["status"], checked["reason_code"]), ("blocked", "rule_failed:minimum_checks"))
        expected = json.loads((self.repo / "expected.json").read_bytes())
        expected.update(version="0.4.2", reason_code="rule_failed:minimum_checks",
                        failed_requirements=["rule:minimum_checks"])
        write(self.repo / "expected.json", expected)
        strict = self.call("package", "install", self.repo, "--workspace", "repo")
        self.assertEqual(self.release(installed=True), checked)
        self.example(self.repo, 4)
        relaxed = self.release()
        self.assertEqual(relaxed["status"], "ready")
        self.assertEqual(checked["evidence"], relaxed["evidence"])
        self.assertNotEqual(checked["snapshot_id"], relaxed["snapshot_id"])
        self.call("package", "replace", self.repo, "--workspace", "repo", code=4)
        self.assertEqual(self.release(installed=True), checked)
        expected.update(status="ready", reason_code="publication_checks_passed", failed_requirements=[])
        write(self.repo / "expected.json", expected)
        self.call("package", "replace", self.repo, "--workspace", "repo")
        self.assertEqual(self.release(installed=True), relaxed)
        self.assertEqual(self.release("--snapshot-id", strict["snapshot_id"], "--evaluation-version",
                                      strict["evaluation_version"], installed=True), checked)
        self.capture["run"]["jobs"].pop()
        write(self.repo / "evidence.json", self.capture)
        self.assertEqual(self.release()["status"], "unknown")
        self.capture["run"]["conclusion"] = "failure"
        write(self.repo / "evidence.json", self.capture)
        self.assertEqual(self.release()["status"], "blocked")

    def test_boolean_groups_unknown_applicability_and_ordered_failures(self):
        missing = leaf("elapsed_days", "lt", 1)
        yes = leaf("sku", "in", ["LT-001", "LT-002"])
        no = leaf("final_sale_at_purchase", "eq", True)
        rules = [
            {"id": "negated", "require": {"not": missing}},
            {"id": "condition", "when": missing, "require": no},
            {"id": "sufficient", "require": {"any": [missing, yes]}},
            {"id": "excluded", "require": {"all": [missing, no]}},
            {"id": "second", "require": {"not": yes}},
        ]
        write(self.shop / FILENAME, {"format": FORMAT, "rules": rules})
        c = self.returns()[2]
        self.assertEqual([item["outcome"] for item in c["rule_evaluation"]["results"]],
                         ["unknown", "unknown", "passed", "failed", "failed"])
        self.assertEqual(c["reason_code"], "rule_failed:excluded")
        self.assertEqual(c["missing_evidence"], ["delivery_event"])
        self.assertEqual(c["failed_requirements"], ["rule:excluded", "rule:second"])

    def test_capture_age_and_attempt_use_verified_facts(self):
        rules = [
            {"id": "fresh", "require": leaf("capture_age_minutes", "lte", 10)},
            {"id": "first", "require": leaf("ci_attempt", "eq", 1)},
        ]
        write(self.repo / FILENAME, {"format": FORMAT, "rules": rules})
        self.capture["run"]["head_sha"] = "0" * 40
        write(self.repo / "evidence.json", self.capture)
        result = self.release()
        fresh, attempt = result["rule_evaluation"]["results"]
        self.assertEqual(fresh["outcome"], "failed")
        self.assertAlmostEqual(fresh["facts"]["capture_age_minutes"], 15.7338, places=3)
        self.assertEqual(attempt["outcome"], "unknown")
        self.assertEqual(result["missing_evidence"], ["main_push_ci"])

    def test_invalid_rules_never_activate_or_run_code(self):
        first = self.call("package", "install", self.shop, "--workspace", "alpha")
        path = self.shop / FILENAME
        expr = leaf("sku", "eq", "LT-001")
        valid = {"id": "a", "require": expr}
        deep = expr
        for _ in range(9):
            deep = {"not": deep}
        bad = [
            {}, {"format": "p2o.rules.v2", "rules": [valid]}, {"format": FORMAT, "rules": []},
            {"format": FORMAT, "rules": [valid, valid]}, {"format": FORMAT, "rules": [dict(valid, id="")]},
            {"format": FORMAT, "rules": [dict(valid, when={"path": "ci_attempt"})]},
            {"format": FORMAT, "rules": [dict(valid, run="agent.py")]},
        ]
        for condition in (leaf("ci_attempt", "lte", 2), leaf("sku", "lte", "z"), leaf("elapsed_days", "lte", True),
                          leaf("elapsed_days", "gt", float("inf")), leaf("elapsed_days", "in", ["20"]),
                          leaf("final_sale_at_purchase", "eq", 1), leaf("sku", "in", []), leaf("sku", "eval", "x"),
                          {"all": []}, {"all": [expr], "any": [expr]}, {"python": "sys.exit()"}, deep):
            bad.append({"format": FORMAT, "rules": [dict(valid, require=condition)]})
        payloads = [json.dumps(case) for case in bad] + [
            '{"format":"p2o.rules.v1","rules":[],"rules":[' + json.dumps(valid) + ']}',
            " " * 65537, "{", "[" * 1500,
        ]
        for i, payload in enumerate(payloads):
            with self.subTest(case=i):
                path.write_text(payload)
                self.assertEqual(self.returns(code=3)["code"], "invalid_data")
                error = self.call("package", "replace", self.shop, "--workspace", "alpha", code=3)["error"]
                self.assertEqual(error["code"], "invalid_data")
        path.unlink()
        path.symlink_to(self.repo / "policy.json")
        self.assertEqual(self.returns(code=3)["code"], "invalid_data")
        self.assertTrue(Workspace("alpha").path.exists())
        self.assertEqual(self.returns(workspace="alpha")[0]["snapshot_id"], first["snapshot_id"])

    def test_rule_binding_ignores_json_layout_and_tests_but_rejects_changed_rules(self):
        from retail_returns.package import Package
        from p2o.workspace import WorkspaceError

        document = self.example(self.shop, 21)
        old = Package.read(self.shop)
        (self.shop / FILENAME).write_text(json.dumps(document, sort_keys=True, indent=4))
        (self.shop / "gold.json").unlink()
        new = Package.read(self.shop)
        self.assertEqual(old.record.snapshot_id, new.record.snapshot_id)
        self.assertNotEqual(old.revision.id, new.revision.id)
        self.example(self.shop, 14)
        with self.assertRaisesRegex(WorkspaceError, "mapping"):
            Package.restore(old.record, Package.read(self.shop).revision.metadata, None, None, ())

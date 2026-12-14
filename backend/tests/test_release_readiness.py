"""Check recorded GitHub evidence and synthetic changes without network access."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o import cli
from p2o.workspace import Workspace
from release_readiness.service import EVALUATOR


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample-data/release-readiness"
SHOP = ROOT / "sample-data/retail-returns"
SHA = "a0f4aa7d964f4c8195c251311f4697fe2756782e"
AT = "2026-12-14T06:00:00Z"


class ReleaseReadinessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"P2O_HOME": str(self.root / "state")}))
        self.directory = self.root / "project"
        shutil.copytree(SAMPLE, self.directory)
        self.path = self.directory / "evidence.json"
        self.capture = json.loads(self.path.read_bytes())
        self.args = ["--workspace", "repo-a"]

    def call(self, *args, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            result = cli.main([*map(str, args), "--json"])
        self.assertEqual(result, code, (args, err.getvalue(), out.getvalue()))
        self.assertEqual((err if not code else out).getvalue(), "")
        return json.loads((out if not code else err).getvalue())

    def package(self, op, *extra, code=0):
        directory = [self.directory] if op in ("install", "replace") else []
        return self.call("package", op, *directory, *self.args, *extra, code=code)

    def query(self, *extra, installed=False, sha=SHA, at=AT, code=0):
        source = self.args if installed else ["--data", self.directory]
        response = self.call("check", "release-readiness", *source, "--commit", sha, "--at", at, *extra, code=code)
        if code:
            return response["error"]["code"]
        self.assertEqual(response["schema_version"], "p2o.check.v1")
        self.assertEqual(response["subject_type"], "GitCommit")
        self.assertEqual(response["capability"], "release-readiness")
        self.assertEqual(response["workspace"], self.args[1] if installed else "release-readiness")
        return response["decisions"][0]

    def save(self):
        self.path.write_text(json.dumps(self.capture))

    def candidate(self):
        # Changing version files in memory is a counterfactual, never a claim about the real commit.
        self.capture["versions"] = dict.fromkeys(self.capture["versions"], "0.4.2")
        self.save()

    def test_check_ignores_test_material_but_install_validates_it(self):
        expected = self.query()
        (self.directory / "expected.json").write_text("broken")
        self.assertEqual(self.query(), expected)
        self.package("install", code=3)
        self.assertFalse(Workspace("repo-a").path.exists())

    def test_command_loads_only_the_requested_domain_and_uses_one_kernel(self):
        script = """
import sys
from p2o.cli import main
selected, other = sys.argv[1:3]
assert main(sys.argv[3:]) == 0
assert selected in sys.modules and other not in sys.modules
assert sys.modules[selected + '.service'].decide is sys.modules['p2o.rules'].decide
"""
        for domain, other, operation, directory, subject in (
            ("retail_returns", "release_readiness", "return-eligibility", SHOP, ["--line", "LINE-C"]),
            ("release_readiness", "retail_returns", "release-readiness", SAMPLE, ["--commit", SHA]),
        ):
            with self.subTest(domain=domain):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", script, domain, other, "check", operation, "--data", str(directory),
                     *subject, "--at", AT, "--json"],
                    cwd=ROOT / "backend", capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["capability"], operation)

    def test_repeated_commit_never_silently_changes_the_subject(self):
        self.assertEqual(self.query("--commit", "b" * 40, code=2), "invalid_request")

    def test_recorded_head_is_green_but_has_no_new_version(self):
        with patch("subprocess.run", side_effect=AssertionError("offline")):
            row = self.query()
            self.assertEqual(row["status"], "blocked")
            self.assertEqual(row["reason_code"], "version_already_released")
            self.assertEqual(row["failed_requirements"], ["unused_version"])
            self.assertEqual(row["missing_evidence"], [])
            self.assertEqual(row["evidence"]["run"]["id"], 49062331475)
            self.assertEqual(len(row["evidence"]["run"]["jobs"]), 4)
            self.assertTrue(row["evidence"]["release_url"].endswith("/v0.4.1"))
            self.assertNotIn("web_path", row)
            installed = self.package("install")
            self.assertEqual(row, self.query(installed=True))
            self.assertEqual(installed["tests"]["asserted"], 1)
            self.assertEqual(self.package("test")["tests"], installed["tests"])

    def test_new_tag_missing_job_failed_job_and_incomplete_run(self):
        self.candidate()
        self.assertEqual(self.query()["status"], "ready")
        run = self.capture["run"]
        job = run["jobs"].pop()
        self.save()
        row = self.query()
        self.assertEqual((row["status"], row["reason_code"]), ("unknown", "missing_required_check"))
        self.assertEqual(row["missing_evidence"], ["check:Playwright UI smoke"])
        job.update(status="in_progress", conclusion=None)
        run["jobs"].append(job)
        self.save()
        self.assertEqual(self.query()["reason_code"], "required_check_pending")
        job.update(status="completed", conclusion="failure")
        self.save()
        row = self.query()
        self.assertEqual((row["status"], row["reason_code"]), ("blocked", "required_check_failed"))
        self.assertEqual(row["failed_requirements"], ["check:Playwright UI smoke"])
        job["conclusion"] = "success"
        run.update(status="in_progress", conclusion=None)
        self.save()
        self.assertEqual(self.query()["status"], "unknown")
        run.update(status="completed", conclusion="failure")
        self.save()
        self.assertEqual(self.query()["reason_code"], "ci_failed")

    def test_foreign_green_job_pr_or_wrong_workflow_cannot_approve(self):
        self.candidate()
        run = self.capture["run"]
        for key, value in (("head_sha", "a"*40), ("event", "pull_request"),
                           ("branch", "other"), ("workflow", "pages.yml")):
            with self.subTest(key=key):
                self.capture["run"] = {**run, key: value}
                self.save()
                self.assertEqual(self.query()["reason_code"], "missing_main_push_ci")
        self.capture["run"] = None
        self.save()
        self.assertEqual(self.query()["status"], "unknown")
        self.capture["main_sha"] = "e"*40
        self.save()
        row = self.query()
        self.assertEqual(row["reason_code"], "main_advanced")
        self.assertEqual(row["missing_evidence"], ["main_push_ci"])

    def test_missing_binding_missing_fact_and_failed_check_are_distinct(self):
        self.candidate()
        policy_path = self.directory / "policy.json"
        policy = json.loads(policy_path.read_bytes())
        policy_path.write_text(json.dumps({**policy, "required_checks": []}))
        self.assertEqual(self.query(code=3), "invalid_data")
        policy_path.write_text(json.dumps(policy))
        self.capture.pop("protected_checks")
        self.save()
        self.assertEqual(self.query()["reason_code"], "missing_check_policy")
        self.capture["protected_checks"] = ["different"]
        self.save()
        self.assertEqual(self.query()["reason_code"], "check_policy_changed")

    def test_version_policy_and_missing_evidence(self):
        self.candidate()
        for key in ("main_sha", "legacy_tags", "tags", "published"):
            original = self.capture.pop(key)
            self.save()
            self.assertEqual(self.query()["status"], "unknown")
            self.capture[key] = original
        self.capture["versions"].pop("VERSION")
        self.save()
        self.assertEqual(self.query()["missing_evidence"], ["VERSION"])
        self.capture["versions"]["VERSION"] = "0.4.2"
        self.capture["versions"].pop("frontend/package.json")
        self.save()
        self.assertEqual(self.query()["missing_evidence"], ["frontend/package.json"])
        self.capture["versions"]["frontend/package.json"] = "0.4.1"
        self.save()
        self.assertEqual(self.query()["reason_code"], "version_mismatch")
        for version, reason in (("0.3.9", "tag_policy_failed"), ("1.01.1", "invalid_version"),
                                ("0.4.2-rc.1", "manual_release_required")):
            self.capture["versions"] = dict.fromkeys(self.capture["versions"], version)
            self.save()
            self.assertEqual(self.query()["reason_code"], reason)
        self.capture["versions"] = dict.fromkeys(self.capture["versions"], "0.5.0")
        self.save()
        self.assertEqual(self.query()["status"], "ready")
        del self.capture["tags"]["archive/v0.5.0"]
        self.save()
        self.assertEqual(self.query()["reason_code"], "tag_policy_failed")

    def test_existing_tag_without_published_release_needs_recovery(self):
        self.capture["published"] = []
        self.save()
        self.assertEqual(self.query()["reason_code"], "tag_without_release")
        self.capture["published"] = ["v0.4.1"]
        del self.capture["tags"]["v0.4.1"]
        self.save()
        self.assertEqual(self.query()["reason_code"], "release_without_tag")

    def test_rejects_bad_time_subject_ambiguous_jobs_and_wrong_repository(self):
        self.assertEqual(self.query(at="2020-01-01T00:00:00Z", code=2), "invalid_request")
        self.assertEqual(self.query(sha="d"*40, code=3), "subject_not_found")
        run = self.capture["run"]
        run["jobs"].append(run["jobs"][0])
        self.save()
        self.assertEqual(self.query(code=3), "invalid_data")
        run["jobs"].pop()
        self.capture["repository"] = "wrong/repo"
        self.save()
        self.assertEqual(self.query(code=3), "invalid_data")

    def test_bad_expectations_never_change_inputs_or_advance_active_revision(self):
        first = self.package("install")
        before = Workspace("repo-a").path.read_bytes()
        self.candidate()
        self.assertEqual(self.query()["status"], "ready")
        problem = self.package("replace", code=4)
        self.assertEqual(problem["error"]["code"], "acceptance_failed")
        self.assertIn("reason_code", problem["error"]["failures"][0]["fields"])
        self.assertEqual(Workspace("repo-a").path.read_bytes(), before)
        self.assertEqual(self.package("show")["revision"], first["revision"])

    def test_history_pins_restart_rollback_and_workspace_isolation(self):
        initial = self.package("install")
        old = self.query(installed=True)
        self.call("package", "install", self.directory, "--workspace", "other")
        self.candidate()
        (self.directory / "expected.json").unlink()
        second = self.package("replace")
        self.assertEqual(second["tests"]["status"], "validation_only")
        self.assertNotEqual(initial["snapshot_id"], second["snapshot_id"])
        shutil.rmtree(self.directory)
        pin = ["--snapshot-id", initial["snapshot_id"], "--evaluation-version", EVALUATOR]
        self.assertEqual(self.query(*pin, installed=True), old)
        self.assertEqual(self.query(installed=True)["status"], "ready")
        self.assertEqual(self.query(*pin[:-1], "unsupported", installed=True, code=3), "evaluator_unavailable")
        self.assertEqual(self.query(*pin[:2], installed=True, code=2), "invalid_request")
        self.args = ["--workspace", "other"]
        self.assertEqual(self.query(installed=True)["status"], "blocked")
        self.assertEqual(self.query("--snapshot-id", second["snapshot_id"], *pin[2:],
                                    installed=True, code=3), "snapshot_unavailable")
        self.args = ["--workspace", "repo-a"]
        self.package("rollback", "--revision", initial["revision"])
        self.assertEqual(self.query(installed=True), old)
        self.assertEqual(len(self.package("show")["history"]), 2)

    def test_workspaces_do_not_switch_domains(self):
        self.package("install")
        self.call("package", "install", SHOP, "--workspace", "shop")
        for source, dest in ((SHOP, "repo-a"), (self.directory, "shop")):
            result = self.call("package", "replace", source, "--workspace", dest, code=3)
            self.assertEqual(result["error"]["code"], "workspace_error")
        self.call("check", "return-eligibility", "--workspace", "repo-a", "--line", "LINE-B", "--at", AT, code=3)
        self.args = ["--workspace", "shop"]
        self.assertEqual(self.query(installed=True, code=3), "workspace_error")
        self.assertEqual(self.package("test")["tests"]["asserted"], 5)

    def test_effective_policy_is_part_of_snapshot_but_expected_answers_are_not(self):
        first = self.package("install")
        (self.directory / "expected.json").unlink()
        second = self.package("replace")
        self.assertEqual(first["snapshot_id"], second["snapshot_id"])
        self.assertNotEqual(first["revision"], second["revision"])
        path = self.directory / "policy.json"
        path.write_text(path.read_text().replace("main-v1", "main-v2"))
        third = self.package("replace")
        self.assertNotEqual(first["snapshot_id"], third["snapshot_id"])

"""Exercise the CLI contract with private SQLite workspaces in a temporary home."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout, closing
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o import cli
from p2o.workspace import Workspace, WorkspaceError
from retail_returns import lookup
from retail_returns.package import ReturnsWorkspace
from retail_returns.service import RetailReturnsService


SAMPLE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
WHEN = "2026-12-06T12:00:00Z"


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.home = self.root / "store #1"
        self.enterContext(patch.dict(os.environ, {"P2O_HOME": str(self.home)}))
        self.package = self.root / "shop"
        shutil.copytree(SAMPLE, self.package)
        self.enterContext(patch.object(lookup, "MIN_CHARS", 0))

    def call(self, *args, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = cli.main([*map(str, args), "--json"])
        self.assertEqual(result, code, (args, out.getvalue(), err.getvalue()))
        self.assertEqual((out if code else err).getvalue(), "")
        return json.loads((err if code else out).getvalue())

    def manage(self, action, workspace="alpha", *extra, code=0):
        directory = [self.package] if action in ("install", "replace") else []
        return self.call("package", action, *directory, "--workspace", workspace, *extra, code=code)

    def check(self, workspace="alpha", *, pin=None, code=0):
        flags = [] if pin is None else [
            "--snapshot-id", pin["snapshot_id"], "--evaluation-version", pin["evaluation_version"],
        ]
        return self.call("check", "return-eligibility", "--workspace", workspace, "--at", WHEN,
                         "--line", "LINE-B", "--line", "LINE-C", *flags, code=code)

    def revise(self, *, update_tests=True):
        manifest = self.package / "p2o.json"
        manifest.write_text(manifest.read_text().replace('"1.0.0"', '"1.1.0"'))
        policy = self.package / "policies.json"
        policy.write_text(policy.read_text().replace('"return_window_days": 14', '"return_window_days": 21'))
        if update_tests:
            gold = self.package / "gold.json"
            data = json.loads(gold.read_text())
            for answer in data["answers"]:
                for line in answer["lines"]:
                    if line["policy_id"] == "RET-02":
                        line["return_window_days"] = 21
                    if line["order_line_id"] == "LINE-B":
                        line.update(status="eligible", reason_code="within_window", deadline_at="2026-12-07T12:00:00Z")
                    if line["order_line_id"] in ("LINE-D1", "LINE-D2"):
                        line["deadline_at"] = "2026-12-19T12:00:00Z"
            gold.write_text(json.dumps(data))

    def test_independent_install_replace_replay_and_rollback(self):
        preflight = self.call("package", "test", self.package)
        self.assertFalse(self.home.exists())
        self.assertEqual(preflight["tests"], {"status": "passed", "questions": 4, "lines_checked": 5, "asserted": 5})
        first = self.manage("install")
        other = self.manage("install", "beta")
        self.assertEqual(first["revision"], preflight["revision"])
        initial = self.check()
        beta = self.check("beta")
        beta_file = Workspace("beta").path
        before = beta_file.read_bytes()
        self.revise()
        # The same line ID refers to a different product in the revised shop.
        lines = self.package / "order_lines.csv"
        lines.write_text(lines.read_text().replace("Arc Desk Lamp", "Reading Lamp"))
        self.assertEqual(self.check(), initial)
        second = self.manage("replace")
        self.assertNotEqual(second["revision"], first["revision"])
        self.assertEqual(second["version"], "1.1.0")
        shutil.rmtree(self.package)
        current = self.check()
        self.assertEqual(current["workspace"], "alpha")
        self.assertEqual(beta["workspace"], "beta")
        b, c = current["decisions"]
        self.assertEqual((b["product_name"], b["status"], b["policy"]["return_window_days"]),
                         ("Reading Lamp", "eligible", 21))
        self.assertEqual(b["evidence"]["delivery"]["record_id"], "EV-B-DEL")
        self.assertIsNone(b["web_path"])
        self.assertEqual((c["status"], c["reason_code"]), ("unknown", "missing_delivery"))
        self.assertEqual(self.check(pin=first), initial)
        self.assertEqual(self.check("beta"), beta)
        self.assertEqual(beta["decisions"][0]["status"], "ineligible")
        self.assertEqual(self.check("beta", pin=second, code=3)["error"]["code"], "snapshot_unavailable")
        self.assertEqual(self.manage("test")["tests"], preflight["tests"])
        self.assertEqual(self.manage("test", "beta")["revision"], other["revision"])
        self.assertEqual(len(self.manage("show")["history"]), 2)
        self.manage("rollback", "beta", "--revision", second["revision"], code=3)
        self.manage("rollback", "alpha", "--revision", first["revision"])
        self.assertEqual(self.check(), initial)
        self.assertEqual(self.check(pin=second), current)
        self.assertEqual(beta_file.read_bytes(), before)

    def test_replacement_validates_case_expectations_before_writing(self):
        original = self.manage("install")
        old_bytes = Workspace("alpha").path.read_bytes()
        self.revise(update_tests=False)
        error = self.manage("replace", code=4)["error"]
        self.assertEqual(error["code"], "acceptance_failed")
        self.assertEqual(error["failures"][0]["order_line_id"], "LINE-B")
        self.assertIn("status", error["failures"][0]["fields"])
        self.assertEqual(old_bytes, Workspace("alpha").path.read_bytes())
        self.assertEqual(self.manage("show")["revision"], original["revision"])
        self.assertEqual(self.check()["decisions"][0]["status"], "ineligible")

    def test_failed_first_install_can_be_retried(self):
        with patch.object(Workspace, "activate", side_effect=sqlite3.IntegrityError("rollback")):
            self.manage("install", code=3)
        self.assertFalse(Workspace("alpha").path.exists())
        self.assertEqual(self.manage("install")["tests"]["asserted"], 5)

    def test_metadata_cannot_reference_nonexistent_rule_fields(self):
        rules = self.package / "rules.json"
        rules.write_text(rules.read_text().replace('"event_at"', '"unmapped_time"'))
        err = self.manage("install", code=3)["error"]
        self.assertIn("unmapped_time", err["message"])
        self.assertFalse(self.home.exists())

    def test_raw_db_flag_does_not_bypass_workspace_resolution(self):
        first = self.manage("install")
        self.call("check", "return-eligibility", "--db", Workspace("alpha").path,
                  "--snapshot-id", first["snapshot_id"], "--evaluation-version", first["evaluation_version"],
                  "--line", "LINE-B", "--at", WHEN, code=3)

        path = Workspace("alpha").path
        before = path.read_bytes()
        self.revise()
        with self.assertRaisesRegex(ValueError, "--workspace"):
            RetailReturnsService(self.package, path).import_dataset(self.package)
        self.assertEqual(path.read_bytes(), before)

    def test_lookup_uses_one_workspace_transaction_and_checks_schema(self):
        first = self.manage("install")
        with patch.object(sqlite3, "connect", wraps=sqlite3.connect) as connect:
            self.assertEqual(self.check(pin=first)["decisions"][0]["status"], "ineligible")
            self.assertEqual(connect.call_count, 1)
        with closing(sqlite3.connect(Workspace("alpha").path)) as db:
            db.execute("PRAGMA user_version = 999")
        self.assertIn("Unsupported", self.check(code=3)["error"]["message"])

    def test_transaction_failure_leaves_no_partial_revision(self):
        original = self.manage("install")
        self.revise()
        with patch.object(Workspace, "activate", side_effect=sqlite3.IntegrityError("rollback")):
            self.manage("replace", code=3)
        self.assertEqual(self.manage("show")["revision"], original["revision"])
        with closing(sqlite3.connect(Workspace("alpha").path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM snapshots").fetchone(), (1,))
            self.assertEqual(connection.execute("SELECT COUNT(DISTINCT snapshot_id) FROM return_offsets_v1").fetchone(), (1,))

    def test_no_demo_files_or_model_required_and_arbitrary_code_is_ignored(self):
        for name in ("questions.json", "gold.json", "rules.json"):
            (self.package / name).unlink()
        (self.package / "verify.py").write_text("raise RuntimeError('never execute package files')")
        entry = self.manage("install")
        self.assertEqual(entry["tests"]["status"], "validation_only")
        self.assertEqual(entry["tests"]["asserted"], 0)
        shutil.rmtree(self.package)
        record = self.check()["decisions"][1]
        self.assertEqual((record["status"], record["missing_evidence"]), ("unknown", ["delivery_event"]))
        self.assertEqual(self.manage("test")["tests"], entry["tests"])

    def test_test_material_has_its_own_identity(self):
        old = self.manage("install")
        original = self.check()
        path = self.package / "questions.json"
        path.write_text(path.read_text().replace("Is LINE-A", "Verify whether LINE-A"))
        new = self.manage("replace")
        self.assertEqual(new["snapshot_id"], old["snapshot_id"])
        self.assertNotEqual(new["revision"], old["revision"])
        self.assertEqual(self.check(), original)
        self.assertEqual(self.manage("rollback", "alpha", "--revision", old["revision"])["revision"], old["revision"])

    def test_rejects_cross_workspace_names_and_mixed_sources(self):
        for bad in ("", "Alpha", "..", "../alpha", "a/b", "a b", "/tmp/shop", "a"*64):
            self.manage("install", bad, code=2)
        self.manage("replace", code=3)
        self.check(code=3)
        self.assertFalse(self.home.exists())
        self.manage("install")
        self.manage("install", code=3)
        self.call("check", "return-eligibility", "--data", self.package, "--workspace", "alpha",
                  "--line", "LINE-C", "--at", WHEN, code=2)
        self.manage("install", "alpha", "--workspace", "beta", code=2)
        self.call("check", "return-eligibility", "--workspace", "beta", "--workspace=alpha",
                  "--line", "LINE-C", "--at", WHEN, code=2)
        alpha = Workspace("alpha").path
        beta = Workspace("beta").path
        self.assertFalse(beta.exists())
        shutil.copyfile(alpha, beta)
        self.check("beta", code=3)
        self.manage("replace", "beta", code=3)
        beta.unlink()
        beta.symlink_to(alpha)
        self.check("beta", code=3)
        self.manage("replace", "beta", code=3)
        self.assertEqual(self.check()["decisions"][0]["status"], "ineligible")

    def test_invalid_manifest_tests_or_bindings_never_activate(self):
        for file in ("p2o.json", "rules.json", "gold.json", "questions.json", "policies.json", "orders.csv"):
            path = self.package / file
            with self.subTest(file=file):
                original = path.read_bytes()
                path.write_text("{")
                self.manage("install", code=3)
                path.write_bytes(original)
        path = self.package / "p2o.json"
        path.write_text(path.read_text().replace("retail-returns-v1", "arbitrary-module"))
        self.manage("install", code=3)
        self.assertFalse(self.home.exists())

    def test_two_simultaneous_installs_cannot_overwrite_each_other(self):
        def install(_):
            try:
                ReturnsWorkspace("alpha").publish(self.package, install=True)
            except WorkspaceError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(install, range(2))), [False, True])
        self.assertEqual(len(self.manage("show")["history"]), 1)

    def test_restart_reads_installed_package_from_another_directory(self):
        self.manage("install")
        shutil.rmtree(self.package)
        command = [sys.executable, "-B", "-m", "p2o", "package", "test", "--workspace", "alpha", "--json"]
        result = subprocess.run(
            command, cwd=self.root, env={"P2O_HOME": str(self.home), "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tests"]["asserted"], 5)

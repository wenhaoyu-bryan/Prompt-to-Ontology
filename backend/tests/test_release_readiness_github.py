"""Collection uses only GET requests and never activates the generated package."""

import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from release_readiness.github import collect, _get
from release_readiness.package import ReleasePackage


SAMPLE = Path(__file__).resolve().parents[2] / "sample-data/release-readiness"


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "fresh"
        self.capture = json.loads((SAMPLE / "evidence.json").read_bytes())
        self.sha = self.capture["commit"]
        self.requested = []
        self.run = self.capture["run"]

    def get(self, path, *, pages=False):
        self.assertTrue(path.startswith("repos/wenhaoyu-bryan/Prompt-to-Ontology/"))
        self.requested.append(path)
        if path.endswith("/branches/main"):
            return {"commit": {"sha": self.sha},
                    "protection": {"required_status_checks": {"contexts": self.capture["protected_checks"]}}}
        if "/contents/" in path:
            self.assertTrue(path.endswith("?ref=" + self.sha))
            name = path.split("/contents/")[1].split("?")[0]
            payload = {
                "VERSION": "0.4.1\n",
                "frontend/package.json": '{"version":"0.4.1"}',
                "frontend/package-lock.json": '{"version":"0.4.1","packages":{"":{"version":"0.4.1"}}}',
                "scripts/legacy-release-tags.json": json.dumps(self.capture["legacy_tags"]),
            }
            return {"content": base64.b64encode(payload[name].encode()).decode(), "encoding": "base64"}
        if "/workflows/" in path:
            self.assertIn("ci.yml/runs?head_sha=" + self.sha + "&event=push&branch=main", path)
            return {"workflow_runs": [{
                **self.run, "head_branch": "main", "path": ".github/workflows/ci.yml",
                "repository": {"full_name": self.capture["repository"]}, "run_attempt": 1,
            }] if self.run else []}
        if "/attempts/1/jobs" in path:
            jobs = [{**j, "head_sha": self.sha, "run_id": self.run["id"]} for j in self.run["jobs"]]
            return {"jobs": jobs, "total_count": len(jobs)}
        self.assertTrue(pages)
        if "/matching-refs/" in path:
            return [{"ref": "refs/tags/" + k, "object": {"sha": v}} for k, v in self.capture["tags"].items()]
        self.assertIn("/releases?", path)
        return [{"tag_name": "v0.4.1", "draft": False}, {"tag_name": "v0.4.2", "draft": True}]

    def test_pinned_files_jobs_and_no_copied_test_or_implicit_activation(self):
        with patch.dict("os.environ", {"P2O_HOME": str(self.folder.parent / "home")}):
            saved = collect(SAMPLE, self.folder, get=self.get)
            self.assertEqual(saved["commit"], self.sha)
            self.assertFalse((self.folder.parent / "home").exists())
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["evidence.json", "p2o.json", "policy.json"])
        package = ReleasePackage.read(self.folder)
        self.assertEqual(package.test()["status"], "validation_only")
        self.assertEqual(package.inputs.capture.published, ["v0.4.1"])
        self.assertEqual(package.bind()[1](self.sha, datetime.now(timezone.utc)).reason_code, "version_already_released")
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            collect(SAMPLE, self.folder, get=self.get)

    def test_collection_preserves_rules_and_rejects_invalid_fields_before_contacting_github(self):
        source = self.folder.parent / "policy"
        shutil.copytree(SAMPLE, source)
        policy = source / "decision-rules.json"
        rule = {"id": "attempt", "require": {"field": "ci_attempt", "op": "lte", "value": 1}}
        document = {"format": "p2o.rules.v1", "rules": [rule]}
        policy.write_text(json.dumps(document))
        collect(source, self.folder, get=self.get)
        self.assertEqual(json.loads((self.folder / policy.name).read_bytes()), document)
        self.assertFalse((self.folder / "expected.json").exists())
        policy.write_text(policy.read_text().replace("ci_attempt", "sku"))
        self.requested.clear()
        with self.assertRaisesRegex(ValueError, "unknown field"):
            collect(source, self.folder.parent / "invalid", get=self.get)
        self.assertFalse(self.requested)

    def test_missing_ci_run_is_not_approval(self):
        self.run = None
        collect(SAMPLE, self.folder, get=self.get)
        package = ReleasePackage.read(self.folder)
        row = package.bind()[1](self.sha, datetime.now(timezone.utc))
        self.assertEqual(row.missing_evidence, ["main_push_ci"])

    def test_race_incomplete_results_or_mismatched_sources_abort_collection(self):
        for problem in ["branch", "repo", "jobs", "attempt", "sha", "path", "error"]:
            def changed(path, **kwargs):
                data = self.get(path, **kwargs)
                if problem == "branch" and path.endswith("/branches/main") and self.requested.count(path) > 1:
                    data["commit"]["sha"] = "a" * 40
                if "workflow_runs" in data:
                    if problem == "repo":
                        data["workflow_runs"][0]["repository"]["full_name"] = "other/project"
                    if problem == "path":
                        data["workflow_runs"][0]["path"] = "pages.yml"
                if "jobs" in data:
                    if problem == "jobs":
                        data["total_count"] += 1
                    if problem == "attempt":
                        data["jobs"][0]["run_attempt"] = 2
                    if problem == "sha":
                        data["jobs"][0]["head_sha"] = "d" * 40
                    if problem == "error":
                        data = {}
                return data
            self.requested.clear()
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                collect(SAMPLE, self.folder, get=changed)
            self.assertFalse(self.folder.exists())

    def test_only_get_and_no_leaked_diagnostic(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=b"[[1],[2]]")) as call:
            self.assertEqual(_get("repos/org/project/releases", pages=True), [1, 2])
        command = call.call_args.args[0]
        self.assertEqual(command[:6], ["gh", "api", "--hostname", "github.com", "--method", "GET"])
        self.assertFalse(call.call_args.kwargs.get("shell"))
        with patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "gh", stderr="do-not-share")):
            with self.assertRaisesRegex(ValueError, "Cannot read GitHub") as error:
                _get("repos/org/project")
        self.assertNotIn("do-not-share", str(error.exception))

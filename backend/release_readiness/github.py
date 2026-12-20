"""Explicit, read-only GitHub collection. Offline checks never import this adapter."""

import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

from p2o.declarative import FILENAME
from p2o.packages import read_rules

from .package import read_definition
from .service import RULE_FIELDS, Capture, Inputs, Job, Run, VERSION_KEYS


def _get(endpoint: str, *, pages=False):
    command = ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    if pages:
        command.extend(["--paginate", "--slurp"])
    try:
        output = subprocess.run([*command, endpoint], check=True, capture_output=True, timeout=45).stdout
    except (subprocess.SubprocessError, OSError):
        raise ValueError(f"Cannot read GitHub endpoint {endpoint}. Check gh access and retry.") from None
    data = json.loads(output)
    return [item for page in data for item in page] if pages else data


def _capture(policy, get):
    repo = f"repos/{policy.repository}"
    branch = f"{repo}/branches/{policy.branch}"
    initial = get(branch)
    sha = initial["commit"]["sha"]

    def contents(path):
        file = get(f"{repo}/contents/{path}?ref={sha}")
        if file.get("encoding") != "base64":
            raise ValueError(f"Cannot decode {path} at the candidate commit")
        return base64.b64decode(file["content"]).decode("utf-8")

    version = contents("VERSION").strip()
    frontend = json.loads(contents("frontend/package.json"))
    lock = json.loads(contents("frontend/package-lock.json"))
    values = [version, frontend["version"], lock["version"], lock["packages"][""]["version"]]
    legacy = json.loads(contents("scripts/legacy-release-tags.json"))
    # The latest run and its attempt determine all jobs. Never merge evidence from different runs.
    endpoint = (f"{repo}/actions/workflows/{policy.workflow}/runs?"
                f"head_sha={sha}&event=push&branch={policy.branch}&per_page=1")
    runs = get(endpoint)["workflow_runs"]
    run = None
    if runs:
        selected = runs[0]
        if (selected["head_sha"] != sha or selected["head_branch"] != policy.branch
                or selected["event"] != "push" or selected["path"] != f".github/workflows/{policy.workflow}"
                or selected["repository"]["full_name"] != policy.repository):
            raise ValueError("GitHub returned a run outside the requested repository, workflow or commit")
        run_id, attempt = selected["id"], selected["run_attempt"]
        jobs = get(f"{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
        if jobs["total_count"] != len(jobs["jobs"]):
            raise ValueError("Incomplete GitHub job list")
        rows = []
        for job in jobs["jobs"]:
            if job["head_sha"] != sha or job["run_id"] != run_id or job.get("run_attempt", attempt) != attempt:
                raise ValueError("Job does not belong to the captured run")
            rows.append(Job(id=job["id"], name=job["name"], status=job["status"], conclusion=job["conclusion"]))
        run = Run(id=run_id, attempt=attempt, head_sha=sha, branch=policy.branch, event="push",
                  workflow=policy.workflow, status=selected["status"], conclusion=selected["conclusion"],
                  jobs=sorted(rows, key=lambda item: item.name))
    tags = {
        ref["ref"].removeprefix("refs/tags/"): ref["object"]["sha"]
        for ref in get(f"{repo}/git/matching-refs/tags/", pages=True)
        if ref["ref"].startswith(("refs/tags/v", "refs/tags/archive/v"))
    }
    published = sorted(row["tag_name"] for row in get(f"{repo}/releases?per_page=100", pages=True)
                       if not row["draft"] and row["tag_name"].startswith("v"))
    final = get(branch)
    if final["commit"]["sha"] != sha:
        raise ValueError("Main advanced during collection. Collect a new snapshot.")
    checks = (final.get("protection") or {}).get("required_status_checks") or {}
    return Capture(repository=policy.repository, captured_at=datetime.now(timezone.utc), commit=sha,
                   main_sha=sha, versions=dict(zip(VERSION_KEYS, values)), legacy_tags=legacy, tags=tags,
                   published=published, run=run, protected_checks=checks.get("contexts"))


def collect(directory: Path, output: Path, *, get=_get):
    manifest, policy = read_definition(directory)
    rules = read_rules(directory, RULE_FIELDS)
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a new output directory. Existing packages are never overwritten.")
    try:
        capture = _capture(policy, get)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("Incomplete GitHub response or version files") from exc
    Inputs(policy=policy, capture=capture)
    output.mkdir(mode=0o700, parents=True)
    for name, model in (("p2o", manifest), ("policy", policy), ("evidence", capture)):
        (output / f"{name}.json").write_text(model.model_dump_json(indent=2) + "\n", encoding="utf-8")
    if rules:
        (output / FILENAME).write_text(rules.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8")
    return {"repository": policy.repository, "commit": capture.commit, "output": str(output),
            "captured_at": capture.captured_at.isoformat()}

"""Local checks and explicit package management."""

import argparse
import csv
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sqlite3
import sys

from pydantic import ValidationError

from p2o.declarative import FILENAME, FORMAT, OPERATORS
from p2o.execution import (
    EvaluationVersionUnavailableError,
    ExecutionRequest,
    SnapshotRequestError,
    SnapshotUnavailableError,
    SubjectNotFoundError,
)
from p2o.runtime import adapter_for, check_workspace, package_for, parse_utc, workspace_json
from p2o.workspace import ApprovalRequired, WorkspaceError
from p2o.packages import AcceptanceError, installed_name, manifest_name, read_rule_file
from p2o.preview import preview_rules
from p2o.ontology.commands import register as register_ontology


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise SnapshotRequestError(message)


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise SnapshotRequestError(f"Specify {option_string} only once")
        setattr(namespace, self.dest, values)


def _version():
    try:
        return version("prompt-to-ontology")
    except PackageNotFoundError:  # Running a checkout with python -m p2o.
        return (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip()


def _source_path(value: str) -> Path:
    if not value:
        raise argparse.ArgumentTypeError("Expected an explicit source path")
    return Path(value)


def _timestamp(value: str) -> datetime:
    try:
        return parse_utc(value)
    except SnapshotRequestError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def parser():
    root = Parser(prog="p2o", description="Build ontologies and run evidence-backed checks locally.", allow_abbrev=False)
    root.add_argument("--version", action="version", version=f"p2o {_version()}")
    actions = root.add_subparsers(required=True, dest="action")
    check = actions.add_parser(
        "check", help="Evaluate one or more records against one snapshot.", allow_abbrev=False,
    )
    capabilities = check.add_subparsers(required=True, dest="capability")
    register_ontology(actions, capabilities, Once)
    returns = capabilities.add_parser(
        "return-eligibility", help="Check return eligibility for order lines.",
        description="Read local files, an existing SQLite snapshot or an installed workspace.",
        allow_abbrev=False,
    )
    release = capabilities.add_parser(
        "release-readiness", help="Check a captured GitHub main commit without publishing anything.",
        allow_abbrev=False,
    )
    release.set_defaults(db=None)
    for command in (returns, release):
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument("--data", type=_source_path, help="Local input directory.")
        if command is returns:
            source.add_argument("--db", type=_source_path, help="Existing Retail Returns SQLite database.")
        source.add_argument("--workspace", action=Once, help="Installed workspace name under P2O_HOME.")
        command.add_argument("--approved", action="store_true", help="Read only approved revisions of --workspace.")
        command.add_argument("--snapshot-id", action=Once, help="Require this snapshot. Supply --evaluation-version too.")
        command.add_argument("--evaluation-version", action=Once, help="Evaluator for the requested snapshot.")
        command.add_argument("--open", action="store_true", help="Open one verified, pinned workspace decision locally.")
        command.add_argument("--json", action="store_true", help="Write a stable JSON envelope for automation.")
    returns.add_argument("--line", action="append", required=True, metavar="ID", help="Order line ID. Repeat for a batch.")
    returns.add_argument("--at", type=_timestamp, required=True, metavar="UTC", help="Request time, e.g. 2026-12-06T12:00:00Z.")
    release.add_argument("--commit", required=True, action=Once, help="Full SHA of the captured commit.")
    release.add_argument("--at", type=_timestamp, metavar="UTC", help="Query time. Defaults to now in UTC.")
    collectors = actions.add_parser("collect", help="Capture evidence in a new directory.", allow_abbrev=False)
    github = collectors.add_subparsers(required=True).add_parser(
        "github-release", help="Read GitHub via gh. Does not install or publish.", allow_abbrev=False,
    )
    github.add_argument("--package", type=_source_path, required=True, help="Directory with p2o.json and policy.json.")
    github.add_argument("--output", type=_source_path, required=True, help="New directory to create.")
    github.add_argument("--json", action="store_true")
    rules = actions.add_parser("rules", help="Describe, validate or preview package rules.", allow_abbrev=False)
    rule_commands = rules.add_subparsers(required=True, dest="operation")
    describe = rule_commands.add_parser("describe", help="List supported fields and operators.", allow_abbrev=False)
    validate = rule_commands.add_parser("validate", help="Check one JSON file offline.", allow_abbrev=False)
    preview = rule_commands.add_parser("preview", help="Compare rules without installing them.", allow_abbrev=False)
    for command in (describe, validate):
        command.add_argument("capability", choices=("return-eligibility", "release-readiness"))
    validate.add_argument("file", type=_source_path)
    preview.add_argument("directory", type=_source_path, help="Local package with baseline rules and inputs.")
    preview.add_argument("--rules", required=True, action=Once, type=_source_path, help="Complete proposed rule file.")
    preview.add_argument("--line", action="append", help="Return line ID. Repeat to check a batch with --at.")
    preview.add_argument("--at", type=_timestamp, action=Once, help="UTC return request time or release check time.")
    for command in (describe, validate, preview):
        command.add_argument("--json", action="store_true", help="Machine-readable output.")
    package = actions.add_parser("package", help="Install, test or replace a local package.", allow_abbrev=False)
    commands = package.add_subparsers(required=True, dest="operation")
    for name, help_text in (
        ("install", "Create a workspace from a local business package."),
        ("replace", "Validate and activate a replacement in an existing workspace."),
        ("propose", "Preview the decision-rules.json in a directory against the installed inputs and tests."),
        ("apply", "Retest and activate an explicitly reviewed rule proposal."),
        ("test", "Check a directory or retest the installed revision."),
        ("show", "Show installed package, active snapshot and revision history."),
        ("approve", "Retest and approve the reviewed active revision for local Web and MCP queries."),
        ("rollback", "Retest and activate an earlier revision in this workspace."),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        if name == "apply":
            sub.add_argument("--review", required=True, action=Once, help="Approved review ID.")
        if name in ("install", "replace", "propose"):
            sub.add_argument("directory", type=_source_path)
        if name == "test":
            sub.add_argument("directory", type=_source_path, nargs="?")
        if name in ("rollback", "approve"):
            sub.add_argument("--revision", action=Once, required=True, help="Revision ID from package show.")
        sub.add_argument("--workspace", action=Once, required=name != "test",
                         help="Local workspace name under P2O_HOME.")
        sub.add_argument("--json", action="store_true", help="Machine-readable output.")
    return root


def run_rules(args):
    if args.operation == "preview":
        adapter = adapter_for(manifest_name(args.directory))
        result = preview_rules(adapter, args.directory, args.rules, lines=args.line, at=args.at)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f"{result['compared']} decisions compared, {result['status_changed']} changed status")
            for case in result["cases"]:
                old, new = case["before"], case["after"]
                outcomes = " ".join(f"{r['id']}={r['outcome']}" for r in new["rule_evaluation"]["results"])
                print(f"{case['subject_id']}  {old['status']} -> {new['status']}  {new['reason_code']}  {outcomes}")
        return
    adapter = adapter_for(package_for(args.capability))
    if args.operation == "validate":
        rules = read_rule_file(args.file, adapter.rule_fields)
        ids = [rule.id for rule in rules.rules]
        if args.json:
            print(json.dumps({"capability": args.capability, "format": FORMAT, "status": "valid",
                              "rule_ids": ids, "sha256": rules.digest}))
        else:
            print(f"valid  {args.capability}  {', '.join(ids)}  sha256={rules.digest}")
        return
    fields = {
        key: {**field.model_dump(exclude_none=True), "operators": OPERATORS[field.kind]}
        for key, field in adapter.rule_fields.items()
    }
    if args.json:
        print(json.dumps({
            "capability": adapter.domain.capability, "file": FILENAME, "format": FORMAT,
            "fields": fields, "groups": ["all", "any", "not"],
            "syntax": {
                "document": {"format": FORMAT, "rules": [
                    {"id": "unique_id", "when": "optional condition", "require": "condition"},
                ]},
                "comparison": ["field", "op", "value"],
                "condition": "comparison, all/any of conditions, or not of a condition",
                "effect": "additional_requirement",
            },
        }))
    else:
        print(f"{adapter.domain.capability}  {FILENAME}  {FORMAT}  groups=all,any,not")
        for key, field in fields.items():
            print(f"{key}  {field['kind']}  {','.join(field['operators'])}  {field['description']}")


def manage_package(args):
    op = args.operation
    if op == "test":
        if (args.directory is None) == (args.workspace is None):
            raise SnapshotRequestError("Specify either a directory or --workspace for package test")
        if args.directory is not None:
            package = adapter_for(manifest_name(args.directory)).package_type.read(args.directory)
            return {**package.describe(), "tests": package.test()}
    name = manifest_name(args.directory) if op in ("install", "replace") else installed_name(args.workspace)
    workspace = adapter_for(name)(args.workspace)
    if op in ("install", "replace"):
        result = workspace.publish(args.directory, install=op == "install")
    elif op == "propose":
        from .reviews import propose
        result = propose(workspace, args.directory)
    elif op == "apply":
        from .reviews import apply_review
        result = apply_review(workspace, args.review)
    elif op == "approve":
        result = workspace.approve(args.revision)
    elif op == "rollback":
        result = workspace.rollback(args.revision)
    else:
        result = workspace.inspect(test=op == "test")
    return {"workspace": args.workspace, **result}


def print_package(args, result):
    if args.json:
        print(json.dumps({"schema_version": "p2o.package-result.v1", **result}, ensure_ascii=False))
        return
    if args.operation == "propose":
        print(f"{result['workspace']}  review={result['review_id']}  {result['tests']['status']}")
        print(f"{result['base']} -> {result['candidate']}  (preview only)")
        print(result["web_path"])
        return
    label = result.get("workspace", "local directory")
    summary = (f"{result['shop']}  {result['order_lines']} lines" if "shop" in result
               else f"{result['repository']}  {result['commit']}")
    print(f"{label}  {result['package']} {result['version']}  {summary}")
    print(f"revision={result['revision']}\nsnapshot_id={result['snapshot_id']}")
    if "approved_revision" in result:
        print(f"approved_revision={result['approved_revision'] or 'none'}")
    if "tests" in result:
        tests = result["tests"]
        questions = "question" if tests["questions"] == 1 else "questions"
        decisions = "decision" if tests["asserted"] == 1 else "decisions"
        print(f"{tests['status']}  {tests['questions']} {questions}  {tests['asserted']} {decisions} asserted")
    for item in result.get("history", []):
        state = "active" if item["revision"] == result["revision"] else "available"
        print(f"{state}  {item['version']}  {item['revision']}")


def run(args):
    subjects = (args.commit,) if hasattr(args, "commit") else tuple(args.line)
    if args.open and (args.workspace is None or len(subjects) != 1):
        raise SnapshotRequestError("--open requires one subject and an installed --workspace")
    at = args.at or datetime.now(timezone.utc)
    if args.workspace is not None:
        return check_workspace(args.workspace, args.capability, subjects, at,
                               args.snapshot_id, args.evaluation_version, approved=args.approved or args.open)
    if args.approved:
        raise SnapshotRequestError("--approved requires --workspace")
    adapter = adapter_for(package_for(args.capability))
    request = ExecutionRequest(adapter.domain, subjects, at, args.snapshot_id, args.evaluation_version)
    return adapter.check_source(request, args.data, args.db)


def _diagnostic(exc):
    if isinstance(exc, AcceptanceError):
        return 4, "acceptance_failed", str(exc)
    if isinstance(exc, ApprovalRequired):
        return 3, "approval_required", str(exc)
    if isinstance(exc, WorkspaceError):
        return 3, "workspace_error", str(exc)
    if isinstance(exc, SnapshotRequestError):
        return 2, "invalid_request", str(exc)
    if isinstance(exc, SubjectNotFoundError):
        return 3, "subject_not_found", str(exc)
    if isinstance(exc, SnapshotUnavailableError):
        return 3, "snapshot_unavailable", str(exc)
    if isinstance(exc, EvaluationVersionUnavailableError):
        return 3, "evaluator_unavailable", str(exc)
    if isinstance(exc, (OSError, sqlite3.Error)):
        name = Path(exc.filename).name if isinstance(exc, OSError) and exc.filename else "database"
        return 3, "source_unavailable", f"Cannot read {name}"
    if isinstance(exc, ValidationError):
        error = exc.errors(include_input=False, include_url=False)[0]
        location = ".".join(map(str, error["loc"])) or exc.title
        return 3, "invalid_data", f"{location}: {error['msg']}"
    return 3, "invalid_data", str(exc)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        args = parser().parse_args(argv)
        if hasattr(args, "handler"):
            args.handler(args)
            return 0
        if args.action == "rules":
            run_rules(args)
            return 0
        if args.action == "collect":
            from release_readiness.github import collect
            saved = collect(args.package, args.output)
            print(json.dumps(saved) if args.json else f"{saved['commit']}  {saved['output']}")
            return 0
        if args.action == "package":
            print_package(args, manage_package(args))
            return 0
        result = run(args)
        if args.open:
            from .browser import open_check
            open_check(result)
    except (ValueError, SubjectNotFoundError, SnapshotUnavailableError,
            EvaluationVersionUnavailableError, OSError, csv.Error, OverflowError, sqlite3.Error) as exc:
        exit_code, code, message = _diagnostic(exc)
        if "--json" in argv:
            error = {"code": code, "message": message}
            if isinstance(exc, AcceptanceError):
                error["failures"] = exc.failures
            print(json.dumps({"error": error}), file=sys.stderr)
        else:
            print(f"p2o: {code}: {message}", file=sys.stderr)
            if isinstance(exc, AcceptanceError):
                for failure in exc.failures:
                    print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return exit_code

    if args.json:
        output = workspace_json(result) if args.workspace is not None else result.as_json()
        print(json.dumps(output, ensure_ascii=False))
    else:
        for row in result.decisions:
            if trace := getattr(row, "rule_evaluation", None):
                summary = " ".join(f"{r.id}={r.outcome}" for r in trace.results)
                print(f"{row.subject_id}  rules  {summary}")
            if args.capability == "release-readiness":
                print(f"{row.repository}@{row.commit}  {row.status} ({row.reason_code})  version={row.version}")
                print(f"captured_at={row.evidence.captured_at.isoformat()}  CI={row.evidence.run_url or 'unknown'}")
                if row.failed_requirements:
                    print("Failed: " + ", ".join(row.failed_requirements))
                if row.missing_evidence:
                    print("Missing: " + ", ".join(row.missing_evidence))
                if row.evidence.release_url:
                    print(row.evidence.release_url)
                continue
            delivery = row.evidence.delivery
            deadline = row.deadline_at.isoformat() if row.deadline_at else "unknown"
            print(f"{row.order_line_id}  {row.status} ({row.reason_code})  policy={row.policy.policy_id}"
                  f"  deadline={deadline}  delivery={delivery.record_id if delivery else 'missing'}")
        first = result.decisions[0]
        print(f"snapshot_id={first.snapshot_id}  evaluation_version={first.evaluation_version}")
    return 0

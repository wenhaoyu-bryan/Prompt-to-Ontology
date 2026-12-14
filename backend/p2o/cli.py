"""Local checks and explicit package management."""

import argparse
import csv
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import re
import sqlite3
import sys

from pydantic import ValidationError

from p2o.execution import (
    EvaluationVersionUnavailableError,
    ExecutionRequest,
    SnapshotRequestError,
    SnapshotUnavailableError,
)
from p2o.workspace import WorkspaceError
from p2o.packages import AcceptanceError
from retail_returns.package import Package, ReturnsWorkspace
from retail_returns.service import (
    RETURN_ELIGIBILITY,
    OrderLineNotFoundError,
    ReturnBeforeOrderError,
    build_snapshot,
    check_returns,
    read_dataset,
    read_snapshot,
)
from retail_returns.snapshots import SnapshotStore


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise SnapshotRequestError(message)


class SingleWorkspace(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise SnapshotRequestError("Specify --workspace only once")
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
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise argparse.ArgumentTypeError("Expected a UTC timestamp such as 2026-12-06T12:00:00Z")


def parser():
    root = Parser(prog="p2o", description="Run evidence-backed checks locally.", allow_abbrev=False)
    root.add_argument("--version", action="version", version=f"p2o {_version()}")
    actions = root.add_subparsers(required=True, dest="action")
    check = actions.add_parser(
        "check", help="Evaluate one or more records against one snapshot.", allow_abbrev=False,
    )
    returns = check.add_subparsers(required=True).add_parser(
        RETURN_ELIGIBILITY.capability, help="Check return eligibility for order lines.",
        description="Read local files, an existing SQLite snapshot or an installed workspace.",
        allow_abbrev=False,
    )
    source = returns.add_mutually_exclusive_group(required=True)
    source.add_argument("--data", type=_source_path, help="Directory with the three CSVs and policies.json.")
    source.add_argument("--db", type=_source_path, help="Existing Retail Returns SQLite database.")
    source.add_argument("--workspace", action=SingleWorkspace, help="Installed workspace name under P2O_HOME.")
    returns.add_argument("--line", action="append", required=True, metavar="ID", help="Order line ID. Repeat for a batch.")
    returns.add_argument("--at", type=_timestamp, required=True, metavar="UTC", help="Request time, e.g. 2026-12-06T12:00:00Z.")
    returns.add_argument("--snapshot-id", help="Require this snapshot. Supply --evaluation-version too.")
    returns.add_argument("--evaluation-version", help="Evaluator for the requested snapshot.")
    returns.add_argument("--json", action="store_true", help="Write a stable JSON envelope for automation.")
    package = actions.add_parser("package", help="Install, test or replace a local package.", allow_abbrev=False)
    commands = package.add_subparsers(required=True, dest="operation")
    for name, help_text in (
        ("install", "Create a workspace from a local business package."),
        ("replace", "Validate and activate a replacement in an existing workspace."),
        ("test", "Check a directory or retest the installed revision."),
        ("show", "Show installed package, active snapshot and revision history."),
        ("rollback", "Retest and activate an earlier revision in this workspace."),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        if name in ("install", "replace"):
            sub.add_argument("directory", type=_source_path)
        if name == "test":
            sub.add_argument("directory", type=_source_path, nargs="?")
        if name == "rollback":
            sub.add_argument("--revision", required=True, help="Revision ID from package show.")
        sub.add_argument("--workspace", action=SingleWorkspace, required=name != "test",
                         help="Local workspace name under P2O_HOME.")
        sub.add_argument("--json", action="store_true", help="Machine-readable output.")
    return root


def manage_package(args):
    op = args.operation
    if op == "test":
        if (args.directory is None) == (args.workspace is None):
            raise SnapshotRequestError("Specify either a directory or --workspace for package test")
        if args.directory is not None:
            package = Package.read(args.directory)
            return {**package.describe(), "tests": package.test()}
    workspace = ReturnsWorkspace(args.workspace)
    if op in ("install", "replace"):
        result = workspace.publish(args.directory, install=op == "install")
    elif op == "rollback":
        result = workspace.rollback(args.revision)
    else:
        result = workspace.inspect(test=op == "test")
    return {"workspace": args.workspace, **result}


def print_package(args, result):
    if args.json:
        print(json.dumps({"schema_version": "p2o.package-result.v1", **result}, ensure_ascii=False))
        return
    label = result.get("workspace", "local directory")
    print(f"{label}  {result['package']} {result['version']}  {result['shop']}  {result['order_lines']} lines")
    print(f"revision={result['revision']}\nsnapshot_id={result['snapshot_id']}")
    if "tests" in result:
        tests = result["tests"]
        print(f"{tests['status']}  {tests['questions']} questions  {tests['asserted']} decisions asserted")
    for item in result.get("history", []):
        state = "active" if item["revision"] == result["revision"] else "available"
        print(f"{state}  {item['version']}  {item['revision']}")


def run(args):
    workspace = ReturnsWorkspace(args.workspace) if args.workspace is not None else None
    request = ExecutionRequest(
        workspace.scope if workspace else RETURN_ELIGIBILITY,
        tuple(args.line), args.at, args.snapshot_id, args.evaluation_version,
    )
    if workspace:
        return workspace.check(request)

    def resolve(snapshot_id):
        if args.data is not None:
            return build_snapshot(read_dataset(args.data))
        return read_snapshot(SnapshotStore(args.db), snapshot_id, line_ids=request.subject_ids)

    return check_returns(request, resolve)


def _diagnostic(exc):
    if isinstance(exc, AcceptanceError):
        return 4, "acceptance_failed", str(exc)
    if isinstance(exc, WorkspaceError):
        return 3, "workspace_error", str(exc)
    if isinstance(exc, (SnapshotRequestError, ReturnBeforeOrderError)):
        return 2, "invalid_request", str(exc)
    if isinstance(exc, OrderLineNotFoundError):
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
        if args.action == "package":
            print_package(args, manage_package(args))
            return 0
        result = run(args)
    except (ValueError, OrderLineNotFoundError, SnapshotUnavailableError, EvaluationVersionUnavailableError,
            OSError, csv.Error, OverflowError, sqlite3.Error) as exc:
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
        output = result.as_json()
        if args.workspace is not None:
            # The web app currently has no named CLI workspace resolver.
            for decision in output["decisions"]:
                decision["web_path"] = None
        print(json.dumps(output, ensure_ascii=False))
    else:
        for row in result.decisions:
            delivery = row.evidence.delivery
            deadline = row.deadline_at.isoformat() if row.deadline_at else "unknown"
            print(f"{row.order_line_id}  {row.status} ({row.reason_code})  policy={row.policy.policy_id}"
                  f"  deadline={deadline}  delivery={delivery.record_id if delivery else 'missing'}")
        first = result.decisions[0]
        print(f"snapshot_id={first.snapshot_id}  evaluation_version={first.evaluation_version}")
    return 0

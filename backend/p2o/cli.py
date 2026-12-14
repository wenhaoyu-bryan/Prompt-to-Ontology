"""Command-line adapter for local, read-only checks."""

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
    check = root.add_subparsers(required=True).add_parser(
        "check", help="Evaluate one or more records against one snapshot.", allow_abbrev=False,
    )
    returns = check.add_subparsers(required=True).add_parser(
        RETURN_ELIGIBILITY.capability, help="Check return eligibility for order lines.",
        description="Read a local dataset or existing SQLite snapshot. No import or activation.",
        allow_abbrev=False,
    )
    source = returns.add_mutually_exclusive_group(required=True)
    source.add_argument("--data", type=_source_path, help="Directory with the three CSVs and policies.json.")
    source.add_argument("--db", type=_source_path, help="Existing Retail Returns SQLite database.")
    returns.add_argument("--line", action="append", required=True, metavar="ID", help="Order line ID. Repeat for a batch.")
    returns.add_argument("--at", type=_timestamp, required=True, metavar="UTC", help="Request time, e.g. 2026-12-06T12:00:00Z.")
    returns.add_argument("--snapshot-id", help="Require this snapshot. Supply --evaluation-version too.")
    returns.add_argument("--evaluation-version", help="Evaluator for the requested snapshot.")
    returns.add_argument("--json", action="store_true", help="Write a stable JSON envelope for automation.")
    return root


def run(args):
    request = ExecutionRequest(
        RETURN_ELIGIBILITY, tuple(args.line), args.at, args.snapshot_id, args.evaluation_version,
    )

    def resolve(snapshot_id):
        if args.data is not None:
            return build_snapshot(read_dataset(args.data))
        return read_snapshot(SnapshotStore(args.db), snapshot_id, line_ids=request.subject_ids)

    return check_returns(request, resolve)


def _diagnostic(exc):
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
        result = run(args)
    except (ValueError, OrderLineNotFoundError, SnapshotUnavailableError, EvaluationVersionUnavailableError,
            OSError, csv.Error, OverflowError, sqlite3.Error) as exc:
        exit_code, code, message = _diagnostic(exc)
        if "--json" in argv:
            print(json.dumps({"error": {"code": code, "message": message}}), file=sys.stderr)
        else:
            print(f"p2o: {code}: {message}", file=sys.stderr)
        return exit_code

    if args.json:
        print(json.dumps(result.as_json(), ensure_ascii=False))
    else:
        for row in result.decisions:
            delivery = row.evidence.delivery
            deadline = row.deadline_at.isoformat() if row.deadline_at else "unknown"
            print(f"{row.order_line_id}  {row.status} ({row.reason_code})  policy={row.policy.policy_id}"
                  f"  deadline={deadline}  delivery={delivery.record_id if delivery else 'missing'}")
        first = result.decisions[0]
        print(f"snapshot_id={first.snapshot_id}  evaluation_version={first.evaluation_version}")
    return 0

"""Command-line transport for generic ontology data. Inputs are inert JSON, never modules."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from ..execution import SnapshotRequestError
from ..runtime import parse_utc
from .evaluation import Query
from .model import Changes, Schema
from .store import Ontology


def register(actions, checks, once):
    def command(group, name, help_text, *, workspace=True, pin=False):
        p = group.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        p.set_defaults(handler=run)
        p.add_argument("--json", action="store_true", help="Emit compact JSON for an agent.")
        if workspace:
            p.add_argument("--workspace", required=True, action=once, help="Local ontology under P2O_HOME.")
        if pin:
            p.add_argument("--snapshot-id", action=once, help="Read exactly this retained input snapshot.")
        return p

    def group(name, purpose):
        p = actions.add_parser(name, help=purpose, allow_abbrev=False)
        return p.add_subparsers(required=True, dest="operation")

    def writes(p):
        p.add_argument("file", help="JSON file or - for stdin. Imports also accept JSON Lines.")
        p.add_argument("--dry-run", action="store_true", help="Validate and show impact without writing.")
        p.add_argument("--expect-revision", action=once, help="Guard edits with the base revision from a preview.")
        p.add_argument("--expect-snapshot", action=once, help="Require the candidate snapshot ID from a preview.")
        p.add_argument("--review-limit", action=once, type=int,
                       help="Maximum number of relation changes shown in a dry run (default 20).")
        return p

    def sources(p):
        p.add_argument("--source-root", action=once, type=Path, help="Verify cited UTF-8 lines under this directory.")

    ont = group("ontology", "Create, inspect and version generic SQLite ontologies.")
    p = command(ont, "create", "Create an isolated ontology workspace.", workspace=False)
    p.add_argument("workspace", metavar="NAME")
    p.add_argument("--schema", action=once, help="Optional initial schema file or - for stdin.")
    command(ont, "describe", "Return the JSON Schema for a complete change.", workspace=False)
    command(ont, "show", "Show identifiers and counts.", pin=True)
    command(ont, "history", "List revisions and recent activations.")
    command(ont, "export", "Emit a reusable JSON document for ontology apply.", pin=True)
    p = writes(command(ont, "apply", "Apply definitions, facts, relations and decisions atomically."))
    sources(p)
    p.add_argument("--decision", action=once, help="Compare this decision in a dry run. Supply --id.")
    p.add_argument("--id", action=once, help="Subject ID to preview.")
    p.add_argument("--at", action=once, type=parse_utc, help="UTC time recorded for both sides of the preview.")
    p = command(checks, "ontology", "Evaluate a declared decision using one local ontology snapshot.", pin=True)
    p.add_argument("--decision", required=True, action=once, help="Decision name from ontology show.")
    p.add_argument("--id", required=True, action="append", help="Subject ID. Repeat for a batch.")
    p.add_argument("--at", action=once, type=parse_utc, help="Record a specific UTC time. Defaults to now.")
    p.add_argument("--evaluation-version", action=once, help="Required together with --snapshot-id.")
    p.set_defaults(handler=run_check)
    p = command(ont, "rollback", "Restore an earlier local revision, preserving history.")
    p.add_argument("--revision", required=True, action=once, help="Target revision.")
    p.add_argument("--expect-revision", required=True, action=once, help="Current revision.")
    sources(command(actions, "validate", "Verify definitions, records, endpoints and snapshot digest.", pin=True))

    schema = group("schema", "Define object types, link types and typed properties.")
    command(schema, "show", "Read current or historical definitions.", pin=True)
    writes(command(schema, "apply", "Apply a complete schema and check existing data."))

    for label in ("facts", "relations"):
        g = group(label, f"Import and query {label} in SQLite.")
        sources(writes(command(g, "import", "Import one record, a JSON array or JSON Lines.")))
        p = command(g, "get", "Read one record by type and stable ID.", pin=True)
        p.add_argument("--type", action=once, required=True)
        p.add_argument("--id", action=once, required=True)
        p = command(g, "list", "List records in stable type and ID order.", pin=True)
        p.add_argument("--type", action=once)
        p.add_argument("--where", action=once, help="Exact JSON property matches. Supply --type.")
        p.add_argument("--limit", action=once, type=int, help="Page size 1–1000, default 50.")
        p.add_argument("--offset", action=once, type=int, help="Use next_offset with the returned snapshot ID.")
        if label == "relations":
            for flag in ("source-type", "source-id", "target-type", "target-id"):
                p.add_argument("--" + flag, action=once)


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"Duplicate JSON key {k!r}")
        result[k] = v
    return result


def _constant(_):
    raise ValueError("Non-finite JSON numbers are not allowed")


def _decode(text):
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
        # Reject escaped lone surrogates and numeric overflow before SQLite or stdout.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        return value
    except RecursionError:
        raise ValueError("JSON nesting is too deep") from None


def _input(name, *, records=False):
    if name == "-":
        text = sys.stdin.read()
    else:
        path = Path(name)
        if not path.is_file():
            raise ValueError("Expected a local JSON file or - for stdin")
        text = path.read_text(encoding="utf-8-sig")
    if not records:
        return _decode(text)
    try:
        value = _decode(text)
        rows = value if isinstance(value, list) else [value]
    except json.JSONDecodeError as exc:
        if exc.msg != "Extra data":
            raise
        rows = []
        for number, line in enumerate(text.split("\n"), 1):
            if line.strip():
                try:
                    rows.append(_decode(line))
                except ValueError as err:
                    raise ValueError(f"JSON Lines row {number}: {err}") from None
    if not rows:
        raise ValueError("Expected at least one record")
    return rows


def _query(args):
    if args.operation == "get":
        return dict(kind=args.type, row_id=args.id, limit=1)
    limit = args.limit if args.limit is not None else 50
    offset = args.offset if args.offset is not None else 0
    if not 1 <= limit <= 1000 or not 0 <= offset <= sys.maxsize - limit - 1:
        raise SnapshotRequestError("Expected --limit 1-1000 and a nonnegative --offset")
    query = dict(kind=args.type, limit=limit, offset=offset)
    if args.where is not None:
        where = _decode(args.where)
        if not isinstance(where, dict) or not where or not args.type:
            raise SnapshotRequestError("Use --where with a nonempty JSON object and --type")
        query["where"] = where
    if args.action == "relations":
        query.update(source_type=args.source_type, source_id=args.source_id,
                     target_type=args.target_type, target_id=args.target_id)
    return query


def dispatch(args):
    op = getattr(args, "operation", None)
    if op == "describe":
        return Changes.contract()
    db = Ontology(args.workspace)
    if op == "create":
        schema = Schema.model_validate(_input(args.schema)) if args.schema is not None else Schema(object_types=[])
        return db.create(schema)
    if op == "rollback":
        return db.rollback(args.revision, expected=args.expect_revision)
    if op in ("apply", "import"):
        preview = None
        if args.action == "ontology" and any(x is not None for x in (args.id, args.decision, args.at)):
            if not (args.dry_run and args.id and args.decision):
                raise SnapshotRequestError("Use --dry-run, --decision and --id together for a preview")
            preview = Query(args.decision, (args.id,), args.at or datetime.now(timezone.utc))
        if args.review_limit is not None and (not args.dry_run or args.review_limit < 0):
            raise SnapshotRequestError("Use --review-limit with --dry-run and a nonnegative number")
        value = _input(args.file, records=op == "import")
        change = Changes.model_validate(value if args.action == "ontology" else {args.action: value})
        return db.apply(change, expected=args.expect_revision, candidate=args.expect_snapshot, dry_run=args.dry_run,
                        preview=preview,
                        review_limit=args.review_limit if args.review_limit is not None else 20,
                        source_root=getattr(args, "source_root", None))
    filters = _query(args) if args.action in ("facts", "relations") else {}
    return db.read(op if args.action == "ontology" else args.action,
                   snapshot_id=getattr(args, "snapshot_id", None),
                   source_root=getattr(args, "source_root", None), **filters)


def run_check(args):
    if (args.snapshot_id is None) != (args.evaluation_version is None):
        raise SnapshotRequestError("Provide both --snapshot-id and --evaluation-version for historical checks")
    query = Query(args.decision, tuple(args.id), args.at or datetime.now(timezone.utc),
                  args.snapshot_id, args.evaluation_version)
    result = Ontology(args.workspace).check(query)
    if args.json:
        print(json.dumps(result.as_json(), ensure_ascii=False, allow_nan=False))
        return
    for item in result.decisions:
        print(f"{result.scope.subject_type}/{item.subject_id}  {item.decision}  {item.status} ({item.reason_code})")
        for rule in item.rule_evaluation.results:
            print(f"  {rule.id}: {rule.outcome}  {json.dumps(rule.facts, ensure_ascii=False)}")
        if item.missing_evidence:
            print("  Missing: " + ", ".join(item.missing_evidence))
            for name in item.missing_evidence:
                field = item.evidence.bindings.get(name)
                if field is None:
                    continue
                if field.ambiguous:
                    print(f"    {name}: multiple paths for single value")
                for path in field.paths:
                    if path.gap:
                        print(f"    {name}: {path.endpoint.type}/{path.endpoint.id}  {path.gap}")
    print(f"snapshot_id={result.decisions[0].snapshot_id}  evaluation_version={result.decisions[0].evaluation_version}")


def run(args):
    result = dispatch(args)
    operation = getattr(args, "operation", None)
    if operation == "export":
        result = result["data"]
    elif operation != "describe":
        result = {"schema_version": "p2o.ontology-result.v1", "workspace": args.workspace, **result}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))

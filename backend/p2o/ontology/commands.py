"""Command-line transport for generic ontology data. Inputs are inert JSON, never modules."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from ..execution import SnapshotRequestError
from ..runtime import parse_utc
from ..workspace import ApprovalRequired
from . import diagnosis, repair, repair_log, requirement_audit, requirement_discovery, requirement_registry
from . import requirement_queue, requirement_triage, rule_options, rule_publish, rule_review, rule_tests
from .evaluation import Query
from .evidence import requirement_excerpt
from .explore import Explorer
from .model import Changes, Evidence, Schema, decode_json
from .source_index import Sources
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
        p = actions.add_parser(name, help=purpose, description=purpose, allow_abbrev=False)
        return p.add_subparsers(required=True, dest="operation")

    def writes(p):
        p.add_argument("file", help="JSON file or - for stdin. Imports also accept JSON Lines.")
        p.add_argument("--dry-run", action="store_true", help="Validate and show impact without writing.")
        p.add_argument("--expect-revision", action=once, help="Guard edits with the base revision from a preview.")
        p.add_argument("--expect-snapshot", action=once, help="Require the candidate snapshot ID from a preview.")
        p.add_argument("--review-limit", action=once, type=int,
                       help="Maximum number of relation changes shown in a dry run (default 20).")
        return p

    def sources(p, *, required=False):
        p.add_argument("--source-root", action=once, type=Path, required=required,
                       help="Verify cited UTF-8 lines under this directory.")

    def page(p):
        p.add_argument("--limit", action=once, type=int, help="Page size 1–1000, default 50.")
        p.add_argument("--offset", action=once, type=int, help="Use next_offset with the returned snapshot ID.")

    def publication(p):
        p.set_defaults(handler=run_publish)
        p.add_argument("--dry-run", action="store_true", help="Check the complete release without approving it.")
        p.add_argument("--reason", action=once, required=True, help="Requirement behind this release.")
        p.add_argument("--reviewer", action=once, help="Local reviewer label. Defaults to the OS username.")

    explore = group("explore", "Discover a local ontology. Start with explore overview --workspace NAME --json.")

    def discovery(name, help_text):
        p = command(explore, name, help_text, pin=True)
        p.set_defaults(handler=run_explore)
        if name not in ("overview", "path"):
            page(p)
        return p

    discovery("overview", "Discover types, fields, directed links, sample IDs and available decisions.")
    p = discovery("search", "Find objects, relations or decisions by text without knowing their types.")
    p.add_argument("text", help="Case-insensitive substring.")
    p.add_argument("--kind", choices=("object", "relation", "decision"), action=once)
    p = discovery("rules", "Trace rules to subject and dependency types, links and field bindings.")
    p.add_argument("--type", action=once, help="Subject or referenced object type.")
    p.add_argument("--link", action=once, help="Referenced link type.")
    p.add_argument("--decision", action=once, help="Exact decision name.")
    for name, help_text in (("neighbors", "Inspect cited links touching one object."),
                            ("path", "Find one shortest path between objects without naming the links.")):
        p = discovery(name, help_text)
        p.add_argument("--type", required=True, action=once, help="Starting object type.")
        p.add_argument("--id", required=True, action=once, help="Starting object ID.")
        p.add_argument("--direction", choices=("both", "out", "in"), action=once, help="Default both.")
        p.add_argument("--link", action=once, help="Optionally restrict traversal to one link type.")
        if name == "path":
            p.add_argument("--to-type", required=True, action=once, help="Destination object type.")
            p.add_argument("--to-id", required=True, action=once, help="Destination object ID.")
            p.add_argument("--max-hops", action=once, type=int, help="Maximum path length 1–32, default 6.")

    repairs = group("repair", "Search original sources for decision gaps and prepare a local review.")
    p = command(repairs, "history", "List confirmed local reviews or inspect one receipt with --id.")
    p.set_defaults(handler=run_repair)
    p.add_argument("--id", type=int, action=once, help="Approval number in this workspace.")
    p.add_argument("--rules", action="store_true", help="Read the separate rule choice history.")
    page(p)
    for name, description in (
        ("propose", "Audit all active decisions, find explicit source claims and preview their impact."),
        ("diagnose", "Explain evidence gaps or test pending items individually against a saved selection."),
        ("compare", "Propose independent rule alternatives on a selection. Recheck all decisions per option."),
        ("test", "Rebuild a comparison. Print blind questions or score independently supplied answers."),
        ("publish", "Review and publish one rule and its answered questions locally. No evidence writes."),
        ("choose", "Human terminal only. Record a rule preference without approving evidence or activating it."),
        ("select", "List pending items or update their dispositions and preview just the accepted edits."),
        ("resume", "Recheck pending items of a confirmed review against current sources and decisions."),
        ("review", "Recheck a saved proposal against current sources and the active snapshot."),
        ("apply", "Human review only. Recheck and confirm the exact proposed batch in a terminal."),
    ):
        p = command(repairs, name, description, pin=name in ("propose", "diagnose"))
        p.set_defaults(handler=run_repair)
        p.add_argument("--source-root", required=True, type=Path, action=once,
                       help="Local source directory. Without a mapping, search Markdown and text for leads only.")
        if name in ("propose", "diagnose"):
            if name == "diagnose":
                p.add_argument("file", nargs="?", help="Verified proposal or selection. Omit to audit local sources.")
                p.add_argument("--item", action="append", metavar="ITEM_ID",
                               help="Test a pending selection item. Repeat for up to 8 independent trials.")
                page(p)
            p.add_argument("--decision", action=once, help="Target gaps in one decision. Impact still covers all.")
            p.add_argument("--id", action=once, help="Limit repairs to one subject of --decision.")
            p.add_argument("--at", type=parse_utc, action=once, help="Pin the UTC evaluation time.")
            p.add_argument("--records", action="append", help="Relative authoritative JSONL file. Repeatable.")
            p.add_argument("--markdown-type", action=once, help="Object type keyed by unique Markdown file stem.")
            p.add_argument("--wiki-link", action=once, help="Explicit wiki reference type, never a business role.")
            p.add_argument("--property", action="append", help="Same-name scalar frontmatter property. Repeatable.")
        elif name == "compare":
            p.add_argument("file", help="Saved repair selection or - for stdin.")
            pending = p.add_mutually_exclusive_group()
            pending.add_argument("--all-pending", action="store_true", help="Simulate all pending items together.")
            pending.add_argument("--item", action="append", help="Include a pending ID in the simulation. Repeatable.")
            p.add_argument("--decision", action=once, help="Suggest edits only for this decision.")
            p.add_argument("--field", action=once, help="Suggest edits only for this binding of --decision.")
        elif name in ("choose", "test", "publish"):
            p.add_argument("file", help="Saved repair comparison.")
            p.add_argument("--selection", action=once, required=True, help="Selection used for comparison.")
            p.add_argument("--option", action=once, required=name != "test", help="Full option ID.")
            if name == "publish":
                publication(p)
                p.add_argument("--answers", action=once, required=True, help="Independently answered question sheet.")
            elif name == "test":
                p.add_argument("--answers", action=once, help="Score a filled question sheet. Omit to print a blank one.")
            else:
                p.add_argument("--reason", action=once, required=True, help="Why this rule fits the requirement.")
                p.add_argument("--reviewer", action=once, help="Local reviewer label. Defaults to the OS username.")
        elif name == "resume":
            p.add_argument("approval_id", type=int, help="Approval number from repair history.")
            p.add_argument("--at", type=parse_utc, action=once, help="UTC time for the new preview.")
        else:
            p.add_argument("file", help="Saved proposal or selection JSON outside the source directory.")
            if name == "select":
                for disposition in ("accept", "reject", "pending"):
                    p.add_argument("--" + disposition, action="append", metavar="ITEM_ID",
                                   help=f"Mark one item {disposition}. Repeatable.")
                p.add_argument("--choices", action=once, help="JSON array of item_id, choice and optional reason.")
            if name == "review":
                p.add_argument("--excerpts", action="store_true", help="Include untrusted original lines locally.")
            if name == "apply":
                p.add_argument("--reviewer", action=once, help="Local reviewer label. Defaults to the OS username.")

    ont = group("ontology", "Create, inspect and version generic SQLite ontologies.")
    p = command(ont, "create", "Create an isolated ontology workspace.", workspace=False)
    p.add_argument("workspace", metavar="NAME")
    p.add_argument("--schema", action=once, help="Optional initial schema file or - for stdin.")
    command(ont, "describe", "Return the JSON Schema for a complete change.", workspace=False)
    command(ont, "show", "Show identifiers and counts.", pin=True)
    command(ont, "history", "List revisions and recent activations.")
    p = command(ont, "discover", "Draft cited requirements and blind questions from Markdown and text.")
    sources(p, required=True)
    page(p)
    p.add_argument("--extract", action=once, help="JSON with explicit source line numbers for an agent-selected clause.")
    p.set_defaults(handler=run_requirements)
    p = command(ont, "triage", "Prioritize duplicate, related and conflicting clauses across the complete source set.")
    sources(p, required=True)
    p.add_argument("--analysis", action=once, help="Optional agent interpretations pinned to this corpus.")
    p.set_defaults(handler=run_triage)
    p = command(ont, "submit-review", "Send a verified triage report to this workspace's local human review queue.")
    sources(p, required=True)
    p.add_argument("file", help="Complete triage JSON or - for stdin.")
    p.add_argument("--dry-run", action="store_true", help="Verify the report without recording a submission.")
    p.set_defaults(handler=run_triage)
    p = command(ont, "review-queue", "Inspect a local requirement submission with its original sources.")
    sources(p, required=True)
    page(p)
    p.add_argument("--queue-id", action=once, help="Exact submitted queue. Defaults to the latest submission.")
    p.add_argument("--priority", action=once, choices=["P0", "P1", "P2", "P3"], help="Show just this priority.")
    p.add_argument("--candidate", action=once, help="Export one original discovery page for a human to review.")
    p.set_defaults(handler=run_triage)
    p = command(ont, "register", "Review one discovery candidate for local monitoring without publishing a rule.")
    p.add_argument("file", help="Saved ontology discover JSON.")
    sources(p, required=True)
    p.add_argument("--candidate", action=once, required=True, help="Exact candidate_id from the report.")
    p.add_argument("--decision", action=once, help="Optional existing decision to monitor.")
    p.add_argument("--field", action=once, help="Field used by that decision.")
    p.add_argument("--supersede", action=once, help="Current registration_id to revise after review.")
    p.add_argument("--reason", action=once, required=True, help="Reason for registering or revising this requirement.")
    p.add_argument("--reviewer", action=once, help="Reviewer label. Defaults to the OS username.")
    p.add_argument("--dry-run", action="store_true", help="Check the registration without recording approval.")
    p.set_defaults(handler=run_requirements)
    command(ont, "registrations", "List local design approvals and their history.").set_defaults(handler=run_requirements)
    p = command(ont, "track", "Review a requirement reference for a tested field without changing its answers.")
    p.add_argument("file", help="One requirement reference without expectations.")
    sources(p, required=True)
    publication(p)
    p = command(ont, "audit-sources", "Find changed requirement citations, dependent rules and cases to review.")
    sources(p, required=True)
    p.add_argument("--evidence-root", action=once, type=Path, help="Also inspect active fact and relation citations.")
    p.add_argument("--excerpts", action="store_true", help="Include changed requirement lines as untrusted text.")
    p.add_argument("--watch", action=once, type=int, metavar="SECONDS",
                   help="Poll until interrupted, printing one JSON line on each change.")
    p.set_defaults(handler=run_source_audit)
    for name, purpose in (("evolve", "Compare a rule edit with current answers and an optional cited requirement."),
                          ("publish", "Review a new version of one tested decision, inheriting every earlier suite.")):
        p = command(ont, name, purpose)
        p.add_argument("file", help="One decisions-only change.")
        p.add_argument("--requirement", action=once, help="Independent p2o.requirement.v1 JSON. Use with --source-root.")
        sources(p)
        if name == "publish":
            publication(p)
            p.add_argument("--proposal", action=once, help="Exact saved evolution report for changing expectations.")
        else:
            p.set_defaults(handler=run_evolution)
    for name, help_text in (("releases", "List local rule releases or inspect a version and its new questions."),
                            ("regress", "Run historical acceptance cases against current or proposed rules.")):
        p = command(ont, name, help_text)
        p.set_defaults(handler=run_regression)
        target = p.add_mutually_exclusive_group()
        target.add_argument("--version", type=int, action=once, help="Local rule version number.")
        if name == "regress":
            target.add_argument("file", nargs="?", help="Optional ontology change to test without activating it.")
    command(ont, "export", "Emit a reusable JSON document for ontology apply.", pin=True)
    p = command(ont, "impact", "Recheck all decisions locally. Preview a change or audit evidence gaps.", pin=True)
    p.set_defaults(handler=run_impact)
    target = p.add_mutually_exclusive_group()
    target.add_argument("file", nargs="?", help="Proposed ontology apply JSON or - for stdin. Omit to audit.")
    target.add_argument("--compare-to", action=once, help="Compare to a retained target snapshot.")
    p.add_argument("--expect-revision", action=once, help="Require this base revision.")
    p.add_argument("--expect-snapshot", action=once, help="Require this exact proposed snapshot.")
    p.add_argument("--at", action=once, type=parse_utc, help="Use one UTC time for both evaluations.")
    p.add_argument("--filter", action=once, choices=("changed", "effects", "status", "gaps", "new-gaps", "all"),
                   help="Select rows. Default gaps for audits and changed for comparisons.")
    p.add_argument("--details", action="store_true", help="Include full rule traces, paths and citations.")
    page(p)
    sources(p)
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
        page(p)
        if label == "relations":
            for flag in ("source-type", "source-id", "target-type", "target-id"):
                p.add_argument("--" + flag, action=once)


def _input(name, *, records=False):
    if name == "-":
        text = sys.stdin.read()
    else:
        path = Path(name)
        if not path.is_file():
            raise ValueError("Expected a local JSON file or - for stdin")
        text = path.read_text(encoding="utf-8-sig")
    if not records:
        return decode_json(text)
    try:
        value = decode_json(text)
        rows = value if isinstance(value, list) else [value]
    except json.JSONDecodeError as exc:
        if exc.msg != "Extra data":
            raise
        rows = []
        for number, line in enumerate(text.split("\n"), 1):
            if line.strip():
                try:
                    rows.append(decode_json(line))
                except ValueError as err:
                    raise ValueError(f"JSON Lines row {number}: {err}") from None
    if not rows:
        raise ValueError("Expected at least one record")
    return rows


def _pagination(args):
    limit = args.limit if args.limit is not None else 50
    offset = args.offset if args.offset is not None else 0
    if not 1 <= limit <= 1000 or not 0 <= offset <= sys.maxsize - limit - 1:
        raise SnapshotRequestError("Expected --limit 1-1000 and a nonnegative --offset")
    return dict(limit=limit, offset=offset)


def _query(args):
    if args.operation == "get":
        return dict(kind=args.type, row_id=args.id, limit=1)
    query = dict(kind=args.type, **_pagination(args))
    if args.where is not None:
        where = decode_json(args.where)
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


def _discover(explorer, args):
    if args.operation == "overview":
        return explorer.overview()
    if args.operation == "search":
        return explorer.search(args.text, kind=args.kind, **_pagination(args))
    if args.operation == "rules":
        return explorer.rules(subject=args.type, link=args.link, decision=args.decision, **_pagination(args))
    start = (args.type, args.id)
    filters = dict(direction=args.direction or "both", link=args.link)
    if args.operation == "neighbors":
        return explorer.neighbors(start, **filters, **_pagination(args))
    return explorer.path(start, (args.to_type, args.to_id), **filters,
                         max_hops=6 if args.max_hops is None else args.max_hops)


def _next_commands(result):
    """Offer read-only argv vectors. Identifiers are data, never shell fragments."""
    pin = [f"--workspace={result['workspace']}", f"--snapshot-id={result['snapshot_id']}", "--json"]

    def neighbors(kind, ident):
        return ["p2o", "explore", "neighbors", f"--type={kind}", f"--id={ident}", *pin]

    op = result["operation"]
    if op == "overview":
        for item in result["object_types"]:
            if item["sample_ids"]:
                yield neighbors(item["name"], item["sample_ids"][0])
        if result["decisions"]:
            yield ["p2o", "explore", "rules", *pin]
            yield ["p2o", "ontology", "impact", *pin]
    elif op == "search" and result["items"]:
        first = result["items"][0]
        row = first["record"]
        if first["kind"] == "object":
            yield neighbors(row["type"], row["id"])
        elif first["kind"] == "relation":
            yield neighbors(row["source_type"], row["source_id"])
            yield neighbors(row["target_type"], row["target_id"])
            yield ["p2o", "explore", "rules", f"--link={row['type']}", *pin]
        else:
            yield ["p2o", "explore", "rules", f"--decision={row['name']}", *pin]
    elif op == "neighbors":
        focus = result["focus"]
        yield ["p2o", "explore", "rules", f"--type={focus['type']}", *pin]
        for d in result["decisions"]:
            yield ["p2o", "check", "ontology", f"--decision={d['name']}", f"--id={focus['id']}",
                   f"--evaluation-version={result['evaluation_version']}", *pin]
        seen = {(focus["type"], focus["id"])}
        for item in result["items"]:
            other = item["object"]
            key = other["type"], other["id"]
            if key not in seen:
                yield neighbors(*key)
                seen.add(key)
                if len(seen) == 4:
                    break
    elif op == "path":
        for key in ("start", "end"):
            yield neighbors(result[key]["type"], result[key]["id"])
    elif op == "rules":
        for item in result["items"]:
            if item["sample_ids"]:
                yield neighbors(item["subject_type"], item["sample_ids"][0])


def run_explore(args):
    view, data = Ontology(args.workspace).population(args.snapshot_id)
    result = {"schema_version": "p2o.explore.v1", "workspace": args.workspace, "operation": args.operation,
              "revision": view.ref.id, **view.provenance().model_dump(), **_discover(Explorer(data), args)}
    result["next_commands"] = [list(cmd) for cmd in dict.fromkeys(map(tuple, _next_commands(result)))]
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def _print_review(report, stream):
    def line(*args):
        print(*args, file=stream)

    def display(obj):
        return json.dumps(obj, ensure_ascii=False, allow_nan=False)

    line(report["state"], report["workspace"], "base", report["base_snapshot_id"])
    line("Searched", report["files"], "files.", "Source mapping", display(report["scope"]),
         "Target", display(report["target"]))
    line(report["audited"], "evaluations.", len(report["unresolved"]), "unresolved input gaps.")
    if "items" in report:
        line("Selection", display(report["counts"]))
        for item in report["items"]:
            line(item["choice"], item["item_id"], item["action"],
                 display({k: v for k, v in item.items() if k not in ("item_id", "action", "choice", "triggers")}))
        if report["unavailable"]:
            line("No longer eligible", display(report["unavailable"]))
    elif report["changes"]:
        line("Full proposal. Confirmation accepts every edit. Use repair select to narrow this batch.")
    risks = report["risks"]
    if any(risks.values()):
        line("Review carefully.", risks["became_unknown"], "verdicts become unknown.",
             risks["new_ambiguities"], "new ambiguous bindings.")
    for kind, edits in (report["changes"] or {}).items():
        for row in edits:
            line(kind, display(row))
    if impact := report["impact"]:
        counts = impact["summary"]
        line("Candidate", impact["snapshot_id"])
        line("Changed verdicts", counts["status_changed"], "Changed basis", counts["basis_changed"],
             "Removed gaps", counts["gaps_removed"], "New gaps", counts["gaps_added"])
        for item in impact["items"]:
            line(display([item["decision"], item["subject_type"], item["subject_id"]]),
                 item["before"]["status"], "->", item["after"]["status"], item["change"])
            for gap in item["after"]["gaps"]:
                if gap["state"] == "new":
                    line("  New gap", display(gap))
    for row in report["unresolved"]:
        line("Unresolved", display([row["decision"], row["subject_id"], row["gap"]["reason"]]), row["reason"])
    for excerpt in report.get("excerpts", []):
        line("Source (untrusted)", display([excerpt["source"], excerpt["locator"], excerpt["text"]]))
    line("Review ID", report["proposal_id"])
    if impact and (any(risks.values()) or counts["gaps_added"]):
        line("Warning.", counts["gaps_added"], "new evidence gaps.",
             risks["became_unknown"], "previously known verdicts become unknown.")


def _print_options(report, stream):
    print("Read-only comparison", report["comparison_id"], file=stream)
    pending = report["pending_effect"]["summary"]
    print("Simulated pending items", len(report["pending_item_ids"]), "of", report["counts"]["pending"],
          "across", pending["total"], "checks. Unknown before and after evidence",
          pending["before"]["unknown"], "->", pending["after"]["unknown"], file=stream)
    for group in report["groups"]:
        print(group["decision"], group["field"], group["diagnosis"], group["focus_scope"], file=stream)
        if group["all_vs_any"]:
            coverage = group["all_vs_any"]
            print("  All vs any differ on", coverage["distinguishing_cases"], "checks.",
                  "" if "acceptance" in group else coverage["next_test"] or "", file=stream)
        if "acceptance" in group:
            suite = group["acceptance"]
            print("  Synthetic questions", len(suite["questions"]), "omitted subjects", suite["omitted_subjects"],
                  "limits", suite["limitations"], file=stream)
            for pair in suite["pairs"]:
                if pair["status"] == "observed":
                    continue
                witness = next((q for q in suite["questions"] if q["question_id"] == pair["witness_id"]), None)
                example = (witness["scenario"] + " " + str(witness["verdicts"])) if witness else ""
                print("   ", " vs ".join(pair["options"]), pair["status"], example, file=stream)
        for option in group["options"]:
            summary = option["summary"]
            print(" ", option["kind"], option["option_id"], file=stream)
            print("   ", summary["after"], "resolved in focus", option["resolved_in_focus"],
                  "of", len(option["focus"]), "risks", option["risks"], file=stream)
            print("   ", option["tradeoff"], file=stream)
            if tests := option.get("regression"):
                print("    Regression", tests["status"], tests["failed"], "of", tests["checked"], "failed",
                      file=stream)
    if not report["groups"]:
        print("No supported rule proposal.", file=stream)
    if report["omitted_groups"]:
        print("Omitted groups. Narrow with --decision and --field.", report["omitted_groups"], file=stream)
    print("Skipped gaps", report["skipped"], "Use --json for evidence and individual changes.", file=stream)


def _choose(db, args):
    if "-" in (args.file, args.selection) or not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ApprovalRequired("Recording a choice requires two saved files and a human terminal")
    report, group, option = rule_review.check(db, args.source_root, _input(args.selection),
                                               _input(args.file), args.option)
    print("Record a preference only. No evidence approval or rule activation.", file=sys.stderr)
    _print_options(report, sys.stderr)
    summary = {k: report[k] for k in ("workspace", "comparison_id", "counts", "pending_item_ids",
                                     "base_revision", "evidence_snapshot_id")}
    summary.update(decision=group["decision"], field=group["field"], original=group["original"],
                   example=group["example"], reason=args.reason, reviewer=args.reviewer,
                   selected={k: option[k] for k in ("kind", "option_id", "changes", "summary", "risks", "tradeoff")})
    print(json.dumps(summary, ensure_ascii=True, indent=2), file=sys.stderr)
    phrase = f"choose {report['comparison_id'][:12]} {args.option[:12]}"
    print(f"Type {phrase!r} to record or Enter to cancel: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != phrase:
        raise ApprovalRequired("Cancelled. No choice was recorded")
    return rule_review.record(db, args.source_root, _input(args.selection), _input(args.file), args.option,
                              report["comparison_id"], args.reviewer, args.reason)


def run_triage(args):
    db = Ontology(args.workspace)
    if args.operation == "triage":
        analysis = _input(args.analysis) if args.analysis else None
        with db.ws.reader() as conn:
            result = requirement_triage.triage(db, conn, args.source_root, analysis=analysis)
    elif args.operation == "submit-review":
        result = requirement_queue.submit(db, args.source_root, _input(args.file), dry_run=args.dry_run)
    else:
        if args.candidate is not None and any(x is not None for x in (args.priority, args.offset, args.limit)):
            raise SnapshotRequestError("Use --candidate without pagination or priority filters")
        result = requirement_queue.review(db, args.source_root, queue_id=args.queue_id, candidate=args.candidate,
                                          priority=args.priority, **_pagination(args))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_requirements(args):
    db = Ontology(args.workspace)
    if args.operation == "discover":
        extraction = _input(args.extract) if args.extract else None
        with db.ws.reader() as conn:
            result = requirement_discovery.discover(db, conn, args.source_root, extraction=extraction, **_pagination(args))
    elif args.operation == "registrations":
        with db.ws.reader() as conn:
            result = dict(workspace=db.ws.name, items=requirement_registry.history(db.ws, conn))
    else:
        def prepare(confirmed_id=None):
            return requirement_registry.register(
                db, args.source_root, _input(args.file), args.candidate, decision=args.decision, field=args.field,
                supersede=args.supersede, reviewer=args.reviewer, reason=args.reason, confirmed_id=confirmed_id)

        if not args.dry_run and (args.file == "-" or not sys.stdin.isatty() or not sys.stderr.isatty()):
            raise ApprovalRequired("Registration requires a saved report and a human terminal. Use --dry-run")
        result = prepare()
        if not args.dry_run:
            print("Review the scope, clause, exceptions, draft questions and untrusted source text.", file=sys.stderr)
            print("Register for monitoring only. No rules, answers or evidence will be activated.", file=sys.stderr)
            print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
            phrase = "register " + result["registration_id"][:12]
            print(f"Type {phrase!r} to register locally or Enter to cancel: ", end="", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip() != phrase:
                raise ApprovalRequired("Cancelled. No requirement was registered")
            result = prepare(result["registration_id"])
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_source_audit(args):
    if args.watch is not None and not 1 <= args.watch <= 86400:
        raise SnapshotRequestError("Choose a watch interval from 1 to 86400 seconds")
    reports = requirement_audit.watch(Ontology(args.workspace), args.source_root, interval=args.watch,
                                      evidence_root=args.evidence_root, excerpts=args.excerpts)
    try:
        for report in reports:
            print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=None if args.watch or args.json else 2),
                  flush=True)
    except KeyboardInterrupt:
        if args.watch is None:
            raise


def run_evolution(args):
    if (args.requirement is None) != (args.source_root is None) or args.file == args.requirement == "-":
        raise SnapshotRequestError("Pair --requirement with --source-root. Use stdin for only one input")
    result = rule_publish.evolve(Ontology(args.workspace), _input(args.file), root=args.source_root,
                                 requirement=_input(args.requirement) if args.requirement is not None else None)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_publish(args):
    db = Ontology(args.workspace)
    paths = [args.file] if args.action == "ontology" else [args.file, args.selection, args.answers]
    if args.operation == "publish" and args.action == "ontology":
        pins = (args.proposal, args.requirement, args.source_root)
        if any(x is not None for x in pins):
            if not all(pins):
                raise SnapshotRequestError("Use --proposal, --requirement and --source-root together")
            paths.extend([args.proposal, args.requirement])
    if not args.dry_run and ("-" in paths or not sys.stdin.isatty() or not sys.stderr.isatty()):
        raise ApprovalRequired("Publishing requires saved files and a human terminal. Preview with --dry-run")
    if paths.count("-") > 1:
        raise SnapshotRequestError("Use stdin for only one input")

    def prepare(confirmed_id=None):
        options = dict(reviewer=args.reviewer, reason=args.reason, confirmed_id=confirmed_id)
        if args.operation == "track":
            return rule_publish.track(db, args.source_root, _input(args.file), **options)
        if args.action == "ontology":
            if args.proposal:
                plan, request = _input(args.proposal), _input(args.requirement)
                if not isinstance(plan, dict) or not isinstance(request, dict):
                    raise ValueError("Use the original requirement and saved proposal objects")
                options.update(proposal=plan, requirement=request, root=args.source_root)
            return rule_publish.from_edit(db, _input(args.file), **options)
        return rule_publish.from_comparison(db, args.source_root, _input(args.selection), _input(args.file),
                                            _input(args.answers), args.option, **options)

    result = prepare()
    if not args.dry_run:
        print("Review the decision, expectations and live impact. This does not approve evidence.", file=sys.stderr)
        if result["origin"].get("requirement"):
            citation = Evidence.model_validate(result["origin"]["requirement"]["citation"])
            excerpt, _ = requirement_excerpt(citation, args.source_root)
            if args.operation == "track":
                print("Confirm that the rule and every existing answer still apply.", file=sys.stderr)
            print("Check the requirement against the cited text (untrusted data).", file=sys.stderr)
            print(json.dumps(excerpt, ensure_ascii=False), file=sys.stderr)
        print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
        phrase = "publish " + result["release_id"][:12]
        print(f"Type {phrase!r} to publish locally or Enter to cancel: ", end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip() != phrase:
            raise ApprovalRequired("Cancelled. No rule release was published")
        result = prepare(result["release_id"])
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_regression(args):
    change = _input(args.file) if getattr(args, "file", None) is not None else None
    result = rule_publish.inspect(Ontology(args.workspace), version=args.version, change=change,
                                  regress=args.operation == "regress")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_repair(args):
    db = Ontology(args.workspace)
    if args.operation == "history":
        log = rule_review if args.rules else repair_log
        result = log.history(db, args.id, **_pagination(args))
    elif args.operation == "compare":
        result = rule_options.compare_options(db, args.source_root, _input(args.file), item_ids=args.item,
                                              all_pending=args.all_pending, decision=args.decision, field=args.field)
        if not args.json:
            return _print_options(result, sys.stdout)
    elif args.operation == "test":
        if [args.file, args.selection, args.answers].count("-") > 1:
            raise SnapshotRequestError("Use stdin for only one input")
        if args.option is not None and args.answers is None:
            raise SnapshotRequestError("Supply --answers to check a specific option")
        current = rule_review.verify(db, args.source_root, _input(args.selection), _input(args.file))
        result = (rule_tests.sheet(current) if args.answers is None
                  else rule_tests.score(current, _input(args.answers), args.option))
    elif args.operation == "choose":
        result = _choose(db, args)
    elif args.operation in ("propose", "diagnose"):
        if args.operation == "diagnose" and args.file is not None:
            if any(v is not None for v in (args.records, args.markdown_type, args.wiki_link, args.property,
                                            args.decision, args.id, args.at, args.snapshot_id)):
                raise SnapshotRequestError("Use the saved document's pinned time, snapshot and source options")
            result, full, index = repair.verified(db, args.source_root, _input(args.file))
        else:
            scope = Sources(records=args.records or [], markdown_type=args.markdown_type,
                            wiki_link=args.wiki_link, properties=args.property or [])
            target = repair.Target(decision=args.decision, id=args.id)
            result, index = repair.propose(db, args.source_root, scope, target, args.at or datetime.now(timezone.utc),
                                           args.snapshot_id)
            full = result
        if args.operation == "diagnose":
            result = diagnosis.diagnose(db, args.source_root, result, full, index, args.item, **_pagination(args))
    elif args.operation == "select":
        if args.choices == args.file == "-":
            raise SnapshotRequestError("Use stdin for only one input")
        updates = _input(args.choices) if args.choices is not None else []
        if not isinstance(updates, list):
            raise ValueError("Expected an array of item choices")
        for name in ("accept", "reject", "pending"):
            updates.extend({"item_id": ident, "choice": name} for ident in getattr(args, name) or [])
        result = repair.select(db, args.source_root, _input(args.file), updates)
    elif args.operation == "resume":
        result = repair.resume(db, args.source_root, args.approval_id, args.at or datetime.now(timezone.utc))
    elif args.operation == "review":
        result = repair.review(db, args.source_root, _input(args.file), excerpts=args.excerpts)
        if not args.json:
            return _print_review(result, sys.stdout)
    else:
        if args.file == "-" or not sys.stdin.isatty() or not sys.stderr.isatty():
            raise ApprovalRequired("Use repair review first. Applying a saved file requires a human terminal")
        document = _input(args.file)
        checked = repair.review(db, args.source_root, document, excerpts=True)
        if checked["state"] not in ("needs_review", "review_only"):
            raise ApprovalRequired("No accepted or rejected items to confirm")
        _print_review(checked, sys.stderr)
        if args.reviewer is not None:
            print("Reviewer label", json.dumps(args.reviewer), file=sys.stderr)
        verb = "apply" if checked["changes"] else "record"
        phrase = verb + " " + checked["proposal_id"][:12]
        print(f"Review all evidence and effects. Type {phrase!r} to confirm or Enter to cancel: ",
              end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip() != phrase:
            raise ApprovalRequired("Cancelled. No changes were made")
        result = repair.apply_reviewed(db, args.source_root, _input(args.file), approved_id=checked["proposal_id"],
                                       reviewer=args.reviewer)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))


def run_impact(args):
    change = Changes.model_validate(_input(args.file)) if args.file is not None else None
    result = Ontology(args.workspace).impact(
        change, at=args.at or datetime.now(timezone.utc), snapshot_id=args.snapshot_id, compare_to=args.compare_to,
        source_root=args.source_root, expected=args.expect_revision, candidate=args.expect_snapshot,
        show=args.filter, details=args.details, **_pagination(args),
    )
    if args.json or args.details:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=None if args.json else 2))
        return
    summary = result["summary"]
    print(f"Read-only {result['mode']}  {summary['total']} decision/subject pairs  "
          f"{summary['after']['with_gaps']} with gaps")
    if tests := result.get("regression"):
        print("Regression", tests["status"], tests["checked"], "checked,", tests["failed"], "failed")
        for failure in tests["failures"]:
            print(json.dumps(failure, ensure_ascii=False))
    if not result["decisions"]:
        print("No decision definitions in scope. There are no verdicts to compare.")
    elif result["mode"] != "audit":
        print("  ".join(f"{key}={summary[key]}" for key in
                        ("added", "removed", "status_changed", "basis_changed", "policy_only", "unchanged")))
    for item in result["items"]:
        previous = (item["before"] or {}).get("status", "-")
        current = (item["after"] or {}).get("status", "-")
        print(f"{item['decision']}  {item['subject_type']}/{item['subject_id']}  "
              f"{previous} -> {current}  {item['change']}")
        if item["changed_rules"]:
            print("  Rule results  " + ", ".join(item["changed_rules"]))
        for gap in (item["after"] or {}).get("gaps", []):
            at = gap.get("at")
            where = f"{at['type']}/{at['id']}" if at else ""
            print(f"  {gap['state']}  {gap.get('field', '')}  {gap['reason']}  {where}  "
                  f"{gap.get('direction', '')}".rstrip())
    if result["next_offset"] is not None:
        print(f"More rows. Continue with --offset {result['next_offset']} on the same inputs.")
    print(f"base_revision={result['base_revision']}  snapshot_id={result['snapshot_id']}")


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

"""Human-approved design requirements. Registration never activates a rule or writes evidence."""

from datetime import datetime, timezone
import getpass

from pydantic import TypeAdapter

from ..workspace import ApprovalRequired, WorkspaceError
from . import repair_log, requirement_discovery
from .evidence import line_range, requirement_excerpt
from .explore import rule_fields
from .model import Evidence, RecordId, canonical, decode_json
from .repair_selection import digest


def history(ws, conn):
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ontology_requirements'")
    if not exists.fetchone():
        return []
    entries, latest = [], {}
    for ident, payload, at in conn.execute(
            "SELECT registration_id, payload, registered_at FROM ontology_requirements ORDER BY sequence"):
        record = decode_json(payload)
        previous = latest.get(record["id"], {})
        if (digest(record) != ident or record["workspace"] != ws.name
                or record["previous"] != (entries[-1]["registration_id"] if entries else None)
                or record["supersedes"] != previous.get("registration_id")
                or record["revision"] != previous.get("revision", 0) + 1):
            raise WorkspaceError("Invalid requirement registration history")
        latest[record["id"]] = dict(record, registration_id=ident, registered_at=at)
        entries.append(latest[record["id"]])
    return entries


def _pins(candidate):
    for role in ("rule", "section", "applies_to", "condition"):
        if candidate[role]:
            yield role, Evidence.model_validate(candidate[role]["citation"])
    for role in ("exceptions", "acceptance"):
        for item in candidate[role]:
            yield role, Evidence.model_validate(item["citation"])


def _binding(view, name, field):
    if name not in view.decisions:
        return None
    definition = view.decisions[name]
    rules = [r for r in definition.policy.rules if field in rule_fields(r)]
    if not rules:
        return None
    return dict(decision=name, field=field, subject_type=definition.subject_type,
                rule_ids=[r.id for r in rules], definition_sha256=digest(definition.model_dump()))


def register(db, root, report, candidate_id, *, reviewer, reason, decision=None, field=None,
             supersede=None, confirmed_id=None):
    """Regenerate on both sides of terminal review, under the writer transaction on confirmation."""
    if not isinstance(report, dict) or (decision is None) != (field is None):
        raise ValueError("Use a saved discovery report. Supply --decision and --field together")
    with db.ws.reader() if confirmed_id is None else db._write() as conn:
        fresh = requirement_discovery.discover(db, conn, root, extraction=report.get("extraction"),
                                               offset=report.get("offset"), limit=report.get("limit"))
        if canonical(fresh) != canonical(report):
            raise WorkspaceError("Discovery, workspace or sources changed. Run ontology discover again")
        candidate = next((r for r in fresh["candidates"] if r["candidate_id"] == candidate_id), None)
        if not candidate:
            raise ValueError("Select a candidate_id from the saved report")
        view = db._current(conn, None)
        binding = _binding(view, decision, field)
        if decision is not None and not binding:
            raise ValueError("Choose a field used by the named decision's rules")
        if not binding and not candidate["applies_to"]:
            raise ApprovalRequired("Unclear scope. Cite the applicable subject with --extract or select a rule field")
        log = history(db.ws, conn)
        latest = {r["id"]: r for r in log}
        prior = next((r for r in latest.values() if r["registration_id"] == supersede), None)
        if supersede is not None and not prior:
            raise WorkspaceError("Supersede only a current registration")
        if prior and prior["binding"] and not binding:
            raise ApprovalRequired("Review the bound field again with --decision and --field")
        for item in latest.values():
            pin = item["candidate"]["rule"]["citation"]
            current = candidate["rule"]["citation"]
            if (item is not prior and pin["source"] == current["source"]
                    and (pin["locator"] == current["locator"] or pin["sha256"] == current["sha256"])):
                raise WorkspaceError("Clause is already monitored. Review it with --supersede")
        if prior and candidate == prior["candidate"] and binding == prior["binding"]:
            raise WorkspaceError("This requirement and binding are already registered")
        # The reviewer can compare extracted phrases with full source lines, including negations.
        originals = {pin.locator: requirement_excerpt(pin, root)[0] for _, pin in _pins(candidate)}
        label = TypeAdapter(RecordId)
        record = dict(
            schema_version="p2o.registration.v1", workspace=db.ws.name, candidate=candidate,
            discovery_id=fresh["discovery_id"], extraction=fresh["extraction"],
            base_revision=view.ref.id, base_snapshot_id=view.ref.snapshot_id, position=repair_log.position(db.ws, conn),
            id=prior["id"] if prior else candidate_id, revision=prior["revision"] + 1 if prior else 1,
            supersedes=supersede, previous=log[-1]["registration_id"] if log else None,
            binding=binding, reviewer=label.validate_python(getpass.getuser() if reviewer is None else reviewer),
            reason=label.validate_python(reason), rule_activated=False, evidence_approved=False, answers_approved=False,
        )
        ident = digest(record)
        if confirmed_id is None:
            replaces = {key: prior[key] for key in ("revision", "candidate", "binding", "reason")} if prior else None
            return dict(record, registration_id=ident, dry_run=True, untrusted_lines=originals, replaces=replaces)
        if confirmed_id != ident:
            raise ApprovalRequired("Requirement registration changed during review. Preview it again")
        conn.execute("""CREATE TABLE IF NOT EXISTS ontology_requirements (
            sequence INTEGER PRIMARY KEY, registration_id TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL, registered_at TEXT NOT NULL)""")
        at = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT INTO ontology_requirements(registration_id, payload, registered_at) VALUES (?,?,?)",
                     (ident, canonical(record), at))
        return dict(record, registration_id=ident, registered_at=at, dry_run=False)


def monitor(ws, conn, view, inspect, read, questions, *, excerpts):
    """Index the latest revision only. Keep design questions separate from released test answers."""
    latest = {r["id"]: r for r in history(ws, conn)}
    items = []
    for record in latest.values():
        candidate = record["candidate"]
        checks = [dict(role=role, **inspect(pin, excerpts=excerpts)) for role, pin in _pins(candidate)]
        changed = [c["status"] for c in checks if c["status"] != "unchanged"]
        primary = checks[0]
        status = next((state for state in changed if state != "moved"), "moved" if changed else "unchanged")
        if primary["status"] in ("unchanged", "moved"):
            pin = Evidence.model_validate(primary.get("observed", primary["citation"]))
            number, _ = line_range(pin)
            observed = requirement_discovery.context_id(read(pin.source), number)
            if status in ("unchanged", "moved") and observed != candidate["context_id"]:
                status = "context_changed"
                primary["observed_context_id"] = observed
        bound = record["binding"]
        current = _binding(view, bound["decision"], bound["field"]) if bound else None
        cases = questions.get((bound["decision"], bound["field"]), []) if bound else []
        item = dict(id=record["id"], registration_id=record["registration_id"], revision=record["revision"],
                    binding=current, reviewed_binding=bound, checks=checks, status=status,
                    coverage="needs_binding" if not current else "related_cases" if cases else "no_cases",
                    draft_questions=len(candidate["questions"]), related_cases=len(cases))
        if current != bound:
            item["binding_changed"] = True
            if status == "unchanged":
                item["status"] = "binding_changed"
        if item["status"] != "unchanged":
            item["action"] = dict(kind="review_registration", state="needs_review",
                                  supersede=record["registration_id"])
            item["questions"] = [dict(version=q["version"], question_id=q["question_id"],
                                      scenario=q["scenario"]) for q in cases]
        items.append(item)
    return items

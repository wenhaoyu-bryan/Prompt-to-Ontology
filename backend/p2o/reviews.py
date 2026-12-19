"""Local rule proposals. The CLI owns staging and activation, the browser records a decision."""

from datetime import datetime, timezone
import json
from urllib.parse import urlencode
from uuid import uuid4

from .declarative import RuleSet
from .packages import AcceptanceError, read_rules
from .workspace import WorkspaceError


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _rules(package):
    rules = package.material.decision_rules
    return rules.model_dump(mode="json") if rules else None


def _impact(base, candidate):
    _, old = base.bind()
    _, new = candidate.bind()
    cases = []
    for question, subject, at in base.review_cases():
        before, after = old(subject, at), new(subject, at)
        cases.append({
            "question": question, "subject": subject, "requested_at": at.isoformat(),
            "before": before.status, "after": after.status,
            "before_reason": before.reason_code, "after_reason": after.reason_code,
            "missing_evidence": list(after.missing_evidence),
        })
    return cases


def _has_reviews(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='p2o_reviews' AND type='table'").fetchone()


def _matching(db, workspace, review_id, expected):
    row = None
    if _has_reviews(db):
        row = db.execute("SELECT report FROM p2o_reviews WHERE id=?", (review_id,)).fetchone()
    if not row:
        raise WorkspaceError("Unknown review")
    report = json.loads(row[0])
    if (report["status"] != expected or report["base"] != workspace.active(db)
            or report["generation"] != workspace.generation(db)):
        raise WorkspaceError("The proposal or active revision has changed. Refresh and review again")
    return report


def propose(runtime, directory):
    """Read only a rule file. Other inputs and acceptance assertions always come from the active revision."""
    rules = read_rules(directory, runtime.rule_fields)
    if not rules:
        raise WorkspaceError("Provide decision-rules.json in the proposal directory")
    ws = runtime.workspace
    with ws.reader() as db:
        base = runtime._load(db)
        if ws.approved(db) != base.revision.id:
            raise WorkspaceError("Approve the installed base revision before proposing additional rules")
        generation = ws.generation(db)
    candidate = base.with_rules(rules)
    if candidate.revision.id == base.revision.id:
        raise WorkspaceError("No change to the installed rules")
    try:
        tests = candidate.test()
    except AcceptanceError as exc:
        tests = {"status": "failed", "failures": exc.failures}
    review_id = uuid4().hex
    report = {
        "review_id": review_id, "status": "pending", "created_at": _now(), "generation": generation,
        "base": base.revision.id, "candidate": candidate.revision.id, "base_snapshot": base.record.snapshot_id,
        "before": _rules(base), "after": _rules(candidate), "tests": tests, "cases": _impact(base, candidate),
        "web_path": "/workspace/check?" + urlencode(dict(workspace=ws.name, view="reviews", review=review_id)),
    }
    with runtime.store.writer() as db:
        if ws.active(db) != report["base"] or ws.generation(db) != generation:
            raise WorkspaceError("The active revision changed during preview")
        db.execute("CREATE TABLE IF NOT EXISTS p2o_reviews (id TEXT PRIMARY KEY, report TEXT NOT NULL)")
        db.execute("INSERT INTO p2o_reviews VALUES (?,?)", (review_id, json.dumps(report)))
    return report


def decide_review(runtime, review_id, decision, reason):
    if decision not in ("approved", "rejected") or not reason.strip():
        raise WorkspaceError("Specify a review decision and reason")
    with runtime.store.writer() as db:
        report = _matching(db, runtime.workspace, review_id, "pending")
        if decision == "approved" and report["tests"]["status"] != "passed":
            raise WorkspaceError("Approval requires passing acceptance assertions")
        report.update(status=decision, reason=reason.strip(), reviewed_at=_now())
        db.execute("UPDATE p2o_reviews SET report=? WHERE id=?", (json.dumps(report), review_id))
    return {"review_id": review_id, "status": decision}


def apply_review(runtime, review_id):
    ws = runtime.workspace
    with runtime.store.writer() as db:
        report = _matching(db, ws, review_id, "approved")
        rules = RuleSet.model_validate(report["after"]).validate_fields(runtime.rule_fields)
        package = runtime._load(db).with_rules(rules)
        if package.revision.id != report["candidate"]:
            raise WorkspaceError("The candidate does not match the reviewed revision")
        tests = package.test()
        if tests["status"] != "passed":
            raise WorkspaceError("Acceptance assertions are required")
        runtime.store.save_record(db, package.record)
        ws.activate(db, package.revision, operation="apply")
        ws.approve(db, package.revision.id)
        report.update(status="applied", applied_at=_now())
        db.execute("UPDATE p2o_reviews SET report=? WHERE id=?", (json.dumps(report), review_id))
    return {**package.describe(), "tests": tests, "review_id": review_id,
            "approved_revision": package.revision.id}


def inspect_reviews(runtime):
    ws = runtime.workspace
    with ws.reader() as db:
        active = ws.active(db)
        generation = ws.generation(db)
        history = ws.history(db)
        reviews = []
        if _has_reviews(db):
            for (raw,) in db.execute("SELECT report FROM p2o_reviews ORDER BY rowid DESC"):
                report = json.loads(raw)
                if report["status"] in ("pending", "approved") and (
                        report["base"] != active or report["generation"] != generation):
                    report["status"] = "stale"
                reviews.append(report)
        approved = ws.approved(db)
        return {"workspace": ws.name, "active": active, "approved_revision": approved,
                "can_review": active == approved, "evaluation_version": runtime.evaluation_version,
                "history": history, "activations": ws.activations(db), "reviews": reviews}


def compare_revisions(runtime, revision, active):
    """Read both revisions in one snapshot. Never compare against a silently changed baseline."""
    with runtime.workspace.reader() as db:
        if runtime.workspace.active(db) != active:
            raise WorkspaceError("The active revision changed")
        previous = runtime._load(db, revision=revision)
        current = runtime._load(db, revision=active)
        return {
            key: {"policies": package.review_policies(), "rules": _rules(package)}
            for key, package in (("previous", previous), ("current", current))
        }

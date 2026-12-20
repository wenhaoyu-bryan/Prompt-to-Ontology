"""Workspace-local repair receipts. All mutations use the snapshot writer's transaction."""

from datetime import datetime, timezone
import json

from ..workspace import WorkspaceError
from .model import canonical


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ontology_repair_log'").fetchone()


def position(ws, db):
    last = db.execute("SELECT coalesce(max(id), 0) FROM ontology_repair_log").fetchone()[0] if _exists(db) else 0
    return {"activation": ws.generation(db), "last_approval": last}


def check_position(ws, db, report):
    actual = position(ws, db)
    if report["position"] != actual:
        raise WorkspaceError("Workspace history changed. Review a new selection")
    # Older whole-batch files do not pin the log. An intervening rejection may leave the revision unchanged.
    if actual["last_approval"] and report["proposal_id"] == report["original_proposal_id"]:
        previous = db.execute("SELECT receipt FROM ontology_repair_log WHERE base_revision=?",
                              (report["base_revision"],))
        if any(json.loads(row[0])["original_proposal_id"] == report["proposal_id"] for row in previous):
            raise WorkspaceError("This proposal has a confirmed review. Use repair resume or review a new selection")


def append(db, report, reviewer, ref):
    # A fresh or older workspace stays byte-for-byte unchanged until its first confirmation.
    db.execute("""CREATE TABLE IF NOT EXISTS ontology_repair_log (
        id INTEGER PRIMARY KEY,
        proposal_id TEXT NOT NULL UNIQUE,
        base_revision TEXT NOT NULL REFERENCES p2o_packages(revision),
        revision TEXT NOT NULL REFERENCES p2o_packages(revision),
        receipt TEXT NOT NULL, items TEXT NOT NULL)""")
    impact = report["impact"]
    summary = {k: report[k] for k in (
        "workspace", "proposal_id", "original_proposal_id", "resumed_from", "target", "scope", "sources_sha256",
        "base_revision", "base_snapshot_id", "requested_at", "evaluation_version", "counts", "risks", "position",
    )}
    summary.update(
        reviewer=reviewer, approved_at=datetime.now(timezone.utc).isoformat(),
        snapshot_id=ref.snapshot_id, revision=ref.id, changed=ref.id != report["base_revision"],
        impact=impact["summary"] if impact else None,
    )
    cursor = db.execute("""INSERT INTO ontology_repair_log
        (proposal_id, base_revision, revision, receipt, items) VALUES (?,?,?,?,?)""",
        (report["proposal_id"], report["base_revision"], ref.id, canonical(summary), canonical(report["items"])))
    return cursor.lastrowid


def _detail(db, approval_id):
    row = None
    if _exists(db):
        row = db.execute("SELECT receipt, items FROM ontology_repair_log WHERE id=?", (approval_id,)).fetchone()
    if not row:
        raise WorkspaceError("Unknown repair approval in this workspace")
    return {"approval_id": approval_id, **json.loads(row[0]), "items": json.loads(row[1])}


def history(ontology, approval_id=None, *, limit=50, offset=0):
    with ontology.ws.reader() as db:
        ontology.ws.active(db)
        result = {"schema_version": "p2o.repair-history.v1", "workspace": ontology.ws.name}
        if approval_id is not None:
            return {**result, **_detail(db, approval_id)}
        rows = []
        if _exists(db):
            rows = db.execute("SELECT id, receipt FROM ontology_repair_log ORDER BY id DESC LIMIT ? OFFSET ?",
                              (limit + 1, offset)).fetchall()
        return {**result, "items": [{"approval_id": key, **json.loads(payload)} for key, payload in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None}


def pending(db, approval_id):
    """Resume only deferred items that have not been reviewed again in a newer receipt."""
    original = _detail(db, approval_id)
    reasons = {item["item_id"]: item["reason"] for item in original["items"] if item["choice"] == "pending"}
    if not reasons:
        raise WorkspaceError("This approval contains no pending items")
    for row, in db.execute("SELECT items FROM ontology_repair_log WHERE id > ?", (approval_id,)):
        for item in json.loads(row):
            reasons.pop(item["item_id"], None)
        if not reasons:
            break
    return reasons

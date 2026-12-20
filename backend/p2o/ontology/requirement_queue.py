"""Persist review submissions locally, without granting authority to change the ontology."""

from datetime import datetime, timezone

from ..workspace import WorkspaceError
from . import requirement_discovery, requirement_registry
from .model import canonical, decode_json
from .requirement_triage import triage
from .source_index import SourceIndex, Sources


def _find(conn, ident):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ontology_requirement_queues'").fetchone():
        return None
    return conn.execute("""SELECT queue_id, submitted_at, analysis FROM ontology_requirement_queues
                           WHERE ? IS NULL OR queue_id=? ORDER BY sequence DESC LIMIT 1""", (ident, ident)).fetchone()


def submit(db, root, report, *, dry_run):
    if not isinstance(report, dict) or report.get("schema_version") != "p2o.triage.v1":
        raise ValueError("Use the complete output of ontology triage")
    with db.ws.reader() if dry_run else db._write() as conn:
        fresh = triage(db, conn, root, analysis=report.get("analysis"))
        if canonical(fresh) != canonical(report):
            raise WorkspaceError("Review inputs changed. Run ontology triage again")
        if not fresh["groups"]:
            raise ValueError("An empty queue cannot be submitted")
        ident = fresh["queue_id"]
        previous = _find(conn, ident)
        timestamp = previous[1] if previous else None
        # Reconstruct the queue from pinned local files on each read. Don't copy raw documents into SQLite.
        if not previous and not dry_run:
            conn.execute("""CREATE TABLE IF NOT EXISTS ontology_requirement_queues (
                sequence INTEGER PRIMARY KEY, queue_id TEXT NOT NULL UNIQUE,
                submitted_at TEXT NOT NULL, analysis TEXT NOT NULL)""")
            timestamp = datetime.now(timezone.utc).isoformat()
            conn.execute("INSERT INTO ontology_requirement_queues(queue_id, submitted_at, analysis) VALUES (?,?,?)",
                         (ident, timestamp, canonical(fresh["analysis"])))
        return dict(workspace=db.ws.name, queue_id=ident, counts=fresh["counts"], dry_run=dry_run,
                    state="preview" if dry_run else "pending_review", submitted_at=timestamp,
                    already_submitted=bool(previous), registered=0, approved=0)


def review(db, root, *, queue_id=None, candidate=None, priority=None, limit=50, offset=0):
    with db.ws.reader() as conn:
        stored = _find(conn, queue_id)
        if not stored:
            raise WorkspaceError("No matching review submission. Run ontology submit-review first")
        ident, submitted_at, payload = stored
        index = SourceIndex(db._current(conn, None), root, Sources())
        result = triage(db, conn, root, index=index, analysis=decode_json(payload))
        if result["queue_id"] != ident:
            raise WorkspaceError("Stale review queue. Recheck the sources and submit a fresh triage report")
        rows = result["candidates"]
        if candidate is not None:
            if candidate not in rows:
                raise ValueError("Choose an original candidate from this queue")
            # Reuse the original one-candidate discovery page and the existing human registration gate.
            return requirement_discovery.discover(db, conn, root, offset=rows[candidate]["offset"], limit=1, index=index)
        registrations = requirement_registry.history(db.ws, conn)
        latest = {r["id"]: r for r in registrations}
        registered = {r["candidate"]["candidate_id"]: r["registration_id"] for r in latest.values()}
        groups = [g for g in result["groups"] if priority is None or g["priority"] == priority]
        page = groups[offset:offset + limit]
        relevant = {i for g in page for i in g["members"]}
        comparisons = {n for g in page for n in g["comparisons"]}
        related = {str(n): result["comparisons"][n] for n in sorted(comparisons)}
        for pair in related.values():
            relevant.update((pair["left"], pair["right"]))
        return dict(workspace=db.ws.name, queue_id=ident, submitted_at=submitted_at, state="pending_review",
                    counts=result["counts"], total=len(groups), offset=offset, priority=priority, groups=page,
                    next_offset=offset + limit if offset + limit < len(groups) else None,
                    comparisons=related, semantics_checked=False,
                    candidates={i: dict(rows[i], registration_id=registered.get(i)) for i in sorted(relevant)})

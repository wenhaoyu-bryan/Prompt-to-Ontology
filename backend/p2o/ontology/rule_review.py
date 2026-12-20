"""Local human preferences for rule alternatives. A preference never activates a snapshot."""

from datetime import datetime, timezone
import getpass
import json

from pydantic import TypeAdapter

from ..workspace import ApprovalRequired, WorkspaceError
from . import repair_log
from .model import RecordId, canonical
from .rule_options import FORMAT, LEGACY, compare_options


def verify(db, root, selection, report):
    if not isinstance(report, dict) or report.get("schema_version") not in (LEGACY, FORMAT):
        raise ValueError("Expected a saved rule comparison")
    ids = report.get("pending_item_ids")
    if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
        raise ValueError("Invalid pending item IDs")
    current = compare_options(db, root, selection, item_ids=ids, decision=report.get("decision"),
                              field=report.get("field"), include_cases=report["schema_version"] == FORMAT)
    if canonical(current) != canonical(report):
        raise WorkspaceError("The comparison changed. Review a fresh preview")
    return current


def check(db, root, selection, report, option_id):
    current = verify(db, root, selection, report)
    for group in current["groups"]:
        for option in group["options"]:
            if option["option_id"] == option_id:
                return current, group, option
    raise ValueError("Specify the full option ID from this comparison")


def record(db, root, selection, report, option_id, confirmed_id, reviewer, reason):
    current, group, option = check(db, root, selection, report, option_id)
    if confirmed_id != current["comparison_id"]:
        raise ApprovalRequired("The comparison changed during review")
    text = TypeAdapter(RecordId)
    receipt = {k: current[k] for k in (
        "workspace", "position", "base_revision", "base_snapshot_id", "requested_at", "evaluation_version",
        "proposal_id", "sources_sha256", "comparison_id", "pending_item_ids", "accepted_snapshot_id",
        "evidence_snapshot_id", "counts",
    )}
    receipt.update(reviewer=text.validate_python(getpass.getuser() if reviewer is None else reviewer),
                   reason=text.validate_python(reason), chosen_at=datetime.now(timezone.utc).isoformat(),
                   activated=False, evidence_approved=False, decision=group["decision"], field=group["field"],
                   option=option)
    with db._write() as conn:
        db._current(conn, current["base_revision"])
        repair_log.check_position(db.ws, conn, selection)
        conn.execute("""CREATE TABLE IF NOT EXISTS ontology_rule_choices (
            id INTEGER PRIMARY KEY, comparison_id TEXT NOT NULL, decision TEXT NOT NULL,
            field TEXT NOT NULL, receipt TEXT NOT NULL, UNIQUE(comparison_id, decision, field))""")
        result = conn.execute("""INSERT INTO ontology_rule_choices (comparison_id,decision,field,receipt)
            VALUES (?,?,?,?) ON CONFLICT(comparison_id,decision,field) DO NOTHING""",
                              (confirmed_id, group["decision"], group["field"], canonical(receipt)))
        if not result.rowcount:
            raise WorkspaceError("This comparison already has a choice for this field")
        return {"choice_id": result.lastrowid, **receipt}


def history(db, ident, *, limit, offset):
    rows = []
    with db.ws.reader() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ontology_rule_choices'").fetchone():
            if ident is not None:
                row = conn.execute("SELECT receipt FROM ontology_rule_choices WHERE id=?", (ident,)).fetchone()
                if row:
                    return {"choice_id": ident, **json.loads(row[0])}
            else:
                rows = conn.execute("""SELECT id,receipt FROM ontology_rule_choices
                    ORDER BY id DESC LIMIT ? OFFSET ?""", (limit + 1, offset)).fetchall()
    if ident is not None:
        raise WorkspaceError("Unknown rule choice in this workspace")
    items = []
    for key, payload in rows[:limit]:
        receipt = json.loads(payload)
        option = receipt.pop("option")
        items.append(dict(choice_id=key, kind=option["kind"], option_id=option["option_id"], **receipt))
    return dict(workspace=db.ws.name, items=items, next_offset=offset + limit if len(rows) > limit else None)

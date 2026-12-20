"""Explain current evidence gaps and isolate the effects of deferred repairs without writing."""

from collections import Counter
import sys

from ..runtime import parse_utc
from . import repair_log
from .diagnostic_checks import diagnose_gap
from .evaluation import Evaluator
from .impact import compare
from .model import canonical
from .repair import Recovery, SELECTION
from .repair_selection import CitationRequired, catalog, compose
from .store import trial_evaluator


MAX_TRIALS = 8


def _active_gaps(engine, full, index, at, choices):
    groups = {}
    for item_id, item in catalog(engine.data, full).items():
        candidate = {"item_id": item_id, "choice": choices.get(item_id),
                     "record": item["record"], "evidence": item["evidence"]}
        for trigger in item["triggers"]:
            groups.setdefault(canonical(trigger), (trigger, []))[1].append(candidate)
    for trigger, matches in groups.values():
        yield diagnose_gap(engine, index, at, trigger, matches, None)
    for row in full["unresolved"]:
        trigger = {k: row[k] for k in ("decision", "subject_type", "subject_id", "gap")}
        problem = {k: v for k, v in row.items() if k not in trigger}
        yield diagnose_gap(engine, index, at, trigger, [], problem)


def _trial(active, baseline, root, index, at, items, pending):
    """Compare accepted vs accepted plus exactly one pending item, never the entire original batch."""
    result = {k: v for k, v in pending.items() if k not in ("reason", "choice")}
    alternatives = [{**i, "choice": "accept"} if i is pending else i for i in items]
    try:
        change = compose(active.data, alternatives)
    except CitationRequired as exc:
        return {**result, "state": "blocked", "reason": str(exc)}
    trial = trial_evaluator(active, change, root)
    impact = compare(baseline, trial, at, show="changed", limit=sys.maxsize, offset=0, details=False)
    recovery = Recovery(trial.data, index)
    findings, affected = [], []
    for row in impact["items"]:
        subject = {k: row[k] for k in ("decision", "subject_type", "subject_id")}
        affected.append({**subject, "change": row["change"],
                         "before": row["before"]["status"], "after": row["after"]["status"]})
        for gap in row["after"]["gaps"]:
            if gap["state"] != "new":
                continue
            resolved = recovery.resolve(row["decision"], gap)
            if isinstance(resolved, str):
                problem = {"reason": resolved, **recovery.leads(row["decision"], gap)}
                matches = []
            else:
                problem, matches = None, resolved
            findings.append(diagnose_gap(trial, index, at, {**subject, "gap": gap}, matches, problem))
    return {**result, "state": "previewed", "snapshot_id": trial.source.snapshot_id,
            "summary": impact["summary"], "affected": affected, "new_findings": findings}


def diagnose(db, root, document, full, index, item_ids, *, limit, offset):
    """Use a regenerated document. No field, edit or decision from a submitted file is trusted."""
    selected = document["schema_version"] == SELECTION
    items = document.get("items", [])
    pending = {i["item_id"]: i for i in items if i["choice"] == "pending"}
    if item_ids and (len(item_ids) > MAX_TRIALS or len(set(item_ids)) != len(item_ids)
                     or not set(item_ids) <= pending.keys()):
        raise ValueError(f"Use up to {MAX_TRIALS} distinct pending --item IDs from a selection")
    trial_ids = item_ids or list(pending)[:MAX_TRIALS]
    with db.ws.reader() as conn:
        view = db._current(conn, document["base_revision"])
        if selected:
            repair_log.check_position(db.ws, conn, document)
        active = Evaluator(db.ws.name, view.load(conn), view.provenance())
    at = parse_utc(document["requested_at"])
    counts, findings = Counter(), []
    choices = {i["item_id"]: i["choice"] for i in items}
    for n, finding in enumerate(_active_gaps(active, full, index, at, choices)):
        counts[finding["category"]] += 1
        if offset <= n < offset + limit:
            findings.append(finding)
    report = {k: document[k] for k in ("workspace", "proposal_id", "base_revision", "base_snapshot_id",
                                      "requested_at", "evaluation_version", "scope", "target", "audited",
                                      "files", "sources_sha256")}
    report.update(schema_version="p2o.repair-diagnosis.v1", dry_run=True, semantics_checked=False,
                  summary={"total_gaps": counts.total(), "by_category": dict(counts)}, findings=findings,
                  next_offset=offset + limit if offset + limit < counts.total() else None)
    if selected:
        candidate = document["impact"]["snapshot_id"] if document["impact"] else None
        baseline = trial_evaluator(active, compose(active.data, items), root, candidate)
        report["selection"] = {"counts": document["counts"], "snapshot_id": baseline.source.snapshot_id,
                               "untested_item_ids": [k for k in pending if k not in trial_ids]}
        report["trials"] = [_trial(active, baseline, root, index, at, items, pending[k]) for k in trial_ids]
    return report

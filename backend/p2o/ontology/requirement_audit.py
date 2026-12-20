"""Read-only requirement monitoring and proposals from reviewed local history."""

from collections import Counter, defaultdict
from time import sleep

from ..workspace import WorkspaceError
from . import repair_log, requirement_registry, rule_evolution, rule_history
from .declarations import Definition
from .evidence import source_reader
from .explore import rule_fields
from .model import Evidence, canonical
from .repair_selection import digest
from .source_audit import evidence_report, inspector


def _questions(entries):
    """Keep each suite's identity, even when two releases have the same question ID."""
    effective = rule_history.answers(entries)
    groups = defaultdict(list)
    for entry in entries:
        for question in (entry["suite"] or {}).get("questions", []):
            qid = question["question_id"]
            name, since, expected = effective[entry["version"], qid]
            owner = entries[since - 1]["origin"].get("requirement", {}).get("id")
            groups[name, question["field"]].append(dict(
                version=entry["version"], question_id=qid, subject_id=question["subject_id"],
                scenario=question["scenario"], question=question["question"], inputs=question["inputs"],
                expected_since=since, expected=expected, answer_requirement=owner,
            ))
    return groups


def _prior_answers(entries, version, questions):
    """Use only approved answers available at that earlier release, never candidate predictions."""
    previous = rule_history.answers(entries[:version])
    amendments = []
    for q in questions:
        key = q["version"], q["question_id"]
        if key in previous and q["expected"] != previous[key][2]:
            amendments.append(dict(version=key[0], question_id=key[1], scenario=q["scenario"],
                                   previous=q["expected"], expected=previous[key][2]))
    return amendments


def _proposal(db, conn, view, data, entries, history, check, questions, root):
    """Known wording can suggest a specific reversal. New wording needs an independent decision."""
    latest = history[-1]["origin"]["requirement"]
    if check["status"] not in ("changed", "moved"):
        return {"kind": "locate_source", "state": "blocked"}
    draft = {key: latest[key] for key in ("format", "id", "decision", "field")}
    draft.update(revision=latest["revision"] + 1, citation=check["observed"])
    if check["status"] == "moved":
        return dict(kind="review_location", state="needs_review", reference=dict(draft, statement=latest["statement"]))

    matches = [r for r in history[:-1] if r["origin"]["requirement"]["citation"]["sha256"]
               == draft["citation"]["sha256"]]
    current = data.decisions[latest["decision"]]
    # Scope suggestions to this requirement's effective answers. Never undo another owner's changes.
    direct = [q for q in questions if q["answer_requirement"] == latest["id"]]
    review_cases = direct or [q for q in questions if q["answer_requirement"] is None]
    sheet = [dict(version=q["version"], question_id=q["question_id"], scenario=q["scenario"],
                  previous=q["expected"], expected=None) for q in review_cases]
    review = dict(kind="review_clause", state="needs_interpretation",
                  requirement=dict(draft, statement=None, expectations=[]), answer_draft=sheet,
                  change={"decisions": [current.model_dump(exclude_defaults=True)]})
    if not matches:
        return review
    prior = matches[-1]
    edits = _prior_answers(entries, prior["version"], direct)
    # If the same wording had contradictory approved meanings, do not prefer the latest one.
    for earlier in matches[:-1]:
        if (canonical(earlier["definition"]) != canonical(prior["definition"])
                or _prior_answers(entries, earlier["version"], direct) != edits):
            return dict(review, reason="ambiguous_history")
    if not edits or len(edits) > 256:
        return dict(review, matched_version=prior["version"], reason="review_scope")
    request = dict(draft, statement=prior["origin"]["requirement"]["statement"], expectations=edits)
    try:
        plan = rule_evolution.plan(db, conn, view, data, Definition.model_validate(prior["definition"]),
                                   requirement=request, root=root)
    except (ValueError, OSError, WorkspaceError):
        # Never offer a publishable proposal if an older definition is incompatible or the text moved again.
        return dict(review, matched_version=prior["version"], reason="recheck_source_and_definition")
    return dict(kind="revisit_policy", matched_version=prior["version"], state=plan["state"],
                change={"decisions": [prior["definition"]]}, requirement=request, proposal=plan)


def audit(db, root, *, evidence_root=None, excerpts=False):
    """Scan only the latest reference for each requirement. Earlier pins remain historical."""
    read = source_reader(root)
    inspect = inspector(root, read=read)
    with db.ws.reader() as conn:
        view = db._current(conn, None)
        data = view.load(conn)
        entries = rule_history.load(db.ws, conn)
        history = defaultdict(list)
        for entry in entries:
            if ref := entry["origin"].get("requirement"):
                history[ref["id"]].append(entry)
        dependencies = defaultdict(list)
        for name, definition in sorted(data.decisions.items()):
            for rule in definition.policy.rules:
                for field in sorted(rule_fields(rule)):
                    dependencies[name, field].append(rule.id)
        questions = _questions(entries)
        tracked = set()
        items = []
        for key, versions in sorted(history.items()):
            release = versions[-1]
            ref = release["origin"]["requirement"]
            scope = ref["decision"], ref["field"]
            tracked.add(scope)
            check = inspect(Evidence.model_validate(ref["citation"]), excerpts=excerpts)
            rules = dependencies.get(scope, [])
            row = dict(id=key, revision=ref["revision"], statement=ref["statement"], version=release["version"],
                       decision=scope[0], field=scope[1], rule_ids=rules, **check)
            if not rules:
                row.update(status="unbound", action={"kind": "review_binding", "state": "blocked"})
            elif check["status"] != "unchanged":
                row["action"] = _proposal(db, conn, view, data, entries, versions, check, questions[scope], root)
            if row["status"] not in ("unchanged", "moved"):
                row["questions"] = [dict(q, priority="direct" if q["answer_requirement"] == key else "related")
                                    for q in questions[scope]]
            items.append(row)
        registrations = requirement_registry.monitor(db.ws, conn, view, inspect, read, questions, excerpts=excerpts)
        for row in registrations:
            if row["binding"] and not row.get("binding_changed"):
                tracked.add((row["binding"]["decision"], row["binding"]["field"]))
        untracked = [dict(decision=name, field=field, rule_ids=ids, cases=len(questions[name, field]))
                     for (name, field), ids in dependencies.items() if (name, field) not in tracked]
        monitored = items + registrations
        summary = Counter(r["status"] for r in monitored)
        pending = [r for r in monitored if r["status"] != "unchanged"]
        evidence = evidence_report(data, evidence_root, entries) if evidence_root is not None else None
        if evidence:
            for link in evidence["simulated_links"]["changes"]:
                link["rule_ids"] = dependencies.get((link["decision"], link["field"]), [])
        report = dict(
            schema_version="p2o.source-audit.v1", dry_run=True, semantics_checked=False,
            workspace=db.ws.name, base_revision=view.ref.id, base_snapshot_id=view.ref.snapshot_id,
            through_version=len(entries), position=repair_log.position(db.ws, conn),
            tracked=len(monitored), counts=dict(summary), untracked=untracked, requirements=items, evidence=evidence,
            registrations=registrations,
            state="review_required" if pending or (evidence and evidence["action"] == "review_evidence") else
                  "no_requirements" if not monitored else "checked",
        )
        return dict(report, audit_id=digest(report))


def watch(db, root, *, interval, **kwargs):
    """Poll in the foreground. Never hold a database connection across sleeps."""
    previous = None
    while True:
        report = audit(db, root, **kwargs)
        if report["audit_id"] != previous:
            previous = report["audit_id"]
            yield report
        if interval is None:
            return
        sleep(interval)

"""Explain proposed behavior changes against independently cited business expectations."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import Field, model_validator

from ..workspace import WorkspaceError
from . import repair_log, rule_history
from .declarations import DecisionName, FieldName
from .evaluation import Evaluator, VERSION
from .evidence import requirement_excerpt
from .impact import compare
from .model import Changes, Evidence, Model, RecordId, canonical
from .repair_selection import digest
from .store import View, _propose


Verdict = Literal["passed", "failed", "unknown"]


class Expectation(Model):
    """A business example applies only to its field, scenario and previous verdict."""

    scenario: RecordId
    previous: Verdict
    expected: Verdict
    version: int | None = Field(default=None, ge=1)
    question_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_target(self):
        if self.previous == self.expected:
            raise ValueError("Specify a changed expectation. All other answers carry forward")
        if (self.version is None) != (self.question_id is None):
            raise ValueError("To target one question, specify both version and question_id")
        return self

    def matches(self, row):
        return (self.scenario == row["scenario"] and self.previous == row["expected"]
                and (self.version is None or (self.version, self.question_id) == (row["version"], row["question_id"])))


class Reference(Model):
    format: Literal["p2o.requirement.v1"]
    id: RecordId
    revision: int = Field(ge=1)
    decision: DecisionName
    field: FieldName
    statement: RecordId
    citation: Evidence


class Requirement(Reference):
    expectations: list[Expectation] = Field(min_length=1, max_length=256)


def pin(req, root, definition, entries):
    if req.decision != definition.name or req.field not in definition.bindings:
        raise ValueError("The requirement must name the proposed decision and one of its fields")
    for release in entries:
        prior = release["origin"].get("requirement")
        if prior and prior["id"] == req.id:
            if (req.decision, req.field) != (prior["decision"], prior["field"]):
                raise WorkspaceError("Requirement ID already belongs to another decision or field")
            if req.revision <= prior["revision"]:
                raise WorkspaceError("Requirement revision must advance beyond the published revision")
    _, citation = requirement_excerpt(req.citation, root)
    return req.model_copy(update={"citation": citation})


def _outside_scope(before, after, field):
    """A field change cannot smuggle in changes to unrelated requirements or conditions."""
    def rest(definition):
        doc = definition.model_dump()
        doc["bindings"].pop(field, None)
        for rule in doc["policy"]["rules"]:
            if rule["require"].get("field") == field:
                rule["require"] = {"field": field}
        return canonical(doc)
    return field not in before.bindings or rest(before) != rest(after)


def _assess(rows, requirement):
    """Derive proposed answers from the stated examples, even if the candidate disagrees."""
    edits, remaining, unmet = [], [], []
    examples = requirement.expectations if requirement else []
    hits = [0] * len(examples)
    for row in rows:
        target = None
        if requirement and row["decision"] == requirement.decision and row["field"] == requirement.field:
            for i, example in enumerate(examples):
                if example.matches(row):
                    if target is not None:
                        raise ValueError("Overlapping requirement examples target the same historical question")
                    target = example
                    hits[i] += 1
        if row["problem"] or target is None:
            if row["problem"] or row["actual"] != row["expected"]:
                remaining.append(row)
            continue
        change = {k: row[k] for k in ("version", "expected_since", "question_id", "scenario", "field",
                                      "subject_id", "question", "inputs")}
        change.update(previous=row["expected"], expected=target.expected, actual=row["actual"])
        edits.append(change)
        if row["actual"] != target.expected:
            unmet.append({"version": row["version"], "question_id": row["question_id"]})
    return edits, remaining, unmet, [i for i, count in enumerate(hits) if not count]


def _scores(original, candidate, edits):
    """Changing the answer key does not require running the evaluator a second time."""
    changed = {(a["version"], a["question_id"]): a["expected"] for a in edits}

    def counts(rows, answers):
        passed = sum(not r["problem"] and r["actual"] == answers.get((r["version"], r["question_id"]), r["expected"])
                     for r in rows)
        return dict(checked=len(rows), passed=passed, failed=len(rows) - passed)

    return {"current_vs_current": counts(original, {}), "proposed_vs_current": counts(candidate, {}),
            "current_vs_revised": counts(original, changed), "proposed_vs_revised": counts(candidate, changed)}


def _live(db, before, original, after, candidate):
    impact = compare(Evaluator(db.ws.name, original, before.provenance()),
                     Evaluator(db.ws.name, candidate, after.provenance()), datetime.now(timezone.utc),
                     show="effects", limit=100, offset=0, details=False)
    # All rows contribute to the summary. Keep individual verdict and evidence changes for review.
    affected = []
    for row in impact["items"]:
        left, right = row["before"], row["after"]
        item = {k: row[k] for k in ("decision", "subject_type", "subject_id", "change",
                                     "changed_rules", "changed_fields", "changed_references")}
        item.update(before=left["status"], after=right["status"],
                    gaps_added=[g for g in right["gaps"] if g["state"] == "new"],
                    gaps_removed=[g for g in left["gaps"] if g["state"] == "removed"])
        affected.append(item)
    return dict(summary=impact["summary"], decisions=impact["decisions"], affected=affected,
                matched=impact["matched"], next_offset=impact["next_offset"])


def _classification(baseline, name, remaining, unmet, unmatched, outside, edits):
    if baseline["failed"]:
        return "baseline_failed", "blocked"
    if name not in baseline["covered_decisions"]:
        return "no_tests", "blocked"
    if outside:
        return "outside_scope", "blocked"
    if remaining:
        return ("mixed" if edits else "regression"), "blocked"
    if unmet or unmatched:
        return "requirement_mismatch", "blocked"
    if not edits:
        return "compatible", "no_adjustments"
    return "requirement_change_candidate", "needs_review"


def plan(db, conn, before, original, definition, *, requirement=None, root=None):
    """Compare two rules and two answer sets on exactly the same historical inputs."""
    if (requirement is None) != (root is None):
        raise ValueError("Provide both --requirement and --source-root")
    name = definition.name
    if name not in original.decisions or definition.subject_type != original.decisions[name].subject_type:
        raise ValueError("Propose an edit to one existing decision with the same subject type")
    entries = rule_history.load(db.ws, conn)
    request = pin(Requirement.model_validate(requirement), root, definition, entries) if requirement is not None else None
    current = original.decisions[name]
    outside = request is not None and _outside_scope(current, definition, request.field)
    candidate, _, snapshot = _propose(original, Changes(decisions=[definition]), None)
    after = View.from_record(snapshot)
    prior, rows = [], []
    baseline = db.regression(conn, original, entries, observations=prior)
    db.regression(conn, candidate, entries, observations=rows)
    edits, remaining, unmet, unmatched = _assess(rows, request)
    classification, state = _classification(baseline, name, remaining, unmet, unmatched, outside, edits)
    report = dict(
        schema_version="p2o.rule-evolution.v1", workspace=db.ws.name, dry_run=True, semantics_checked=False,
        classification=classification, state=state, decision=name, evaluation_version=VERSION,
        base_revision=before.ref.id, base_snapshot_id=before.ref.snapshot_id, snapshot_id=snapshot.snapshot_id,
        position=repair_log.position(db.ws, conn), through_version=len(entries),
        previous_release_id=entries[-1]["release_id"] if entries else None,
        original=current.model_dump(exclude_defaults=True), definition=definition.model_dump(exclude_defaults=True),
        requirement=request.data() if request else None, adjustments=edits, regressions=remaining,
        unmet_questions=unmet, unmatched_expectations=unmatched, outside_scope=outside,
        uncovered_decisions=baseline["uncovered_decisions"], baseline_failures=baseline["failures"],
        scores=_scores(prior, rows, edits), live=_live(db, before, original, after, candidate),
    )
    return dict(report, proposal_id=digest(report))

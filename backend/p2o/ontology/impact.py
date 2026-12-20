"""Compare observed decisions across two populations without activating either of them."""

from collections import defaultdict
from datetime import datetime

from .evaluation import Decision, Evaluator, Query
from .model import canonical


BATCH_SIZE = 64


def _gaps(result: Decision):
    """Report observed gaps even when another requirement decides the verdict."""
    if result.reason_code == "no_applicable_rules":
        yield {"reason": "no_applicable_rules", "rule_ids": [r.id for r in result.rule_evaluation.results]}

    uncited = {row.key for row in result.evidence.objects if not row.citations}
    for name, field in result.evidence.bindings.items():
        context = {"field": name, "rule_ids": [r.id for r in result.rule_evaluation.results if name in r.facts]}
        if field.ambiguous:
            yield {**context, "reason": "ambiguous_binding", "paths": len(field.paths)}
        for path in field.paths:
            reason = path.gap
            at = path.endpoint
            extra = {}
            if reason and reason.startswith("missing_link:"):
                step = field.binding.path[len(path.links)]
                extra = {"direction": step.direction}
            elif reason and field.binding.edge_property:
                at = path.links[-1]
            elif not reason and field.binding.property and at.key in uncited:
                reason = f"uncited_property:{at.type}.{field.binding.property}"
            if reason:
                yield {**context, "reason": reason, "at": at.data(), **extra,
                       "links": [edge.data() for edge in path.links]}


def _gap_index(result):
    if result is None:
        return {}
    # A renamed rule or a third competing path does not create a second gap at the same binding.
    return {canonical({k: v for k, v in gap.items() if k not in ("rule_ids", "paths")}): gap
            for gap in _gaps(result)}


def _gap_diff(old, new):
    previous = _gap_index(old)
    current = previous if old is new else _gap_index(new)
    before = [{**gap, "state": "retained" if key in current else "removed"} for key, gap in previous.items()]
    after = [{**gap, "state": "retained" if key in previous else "new"} for key, gap in current.items()]
    return before, after, len(current.keys() - previous.keys()), len(previous.keys() - current.keys())


def _different(left, right):
    return sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))


def _definition_diff(old, new):
    if old is None or new is None:
        return {"change": "added" if new else "removed"}
    if canonical(old.model_dump()) == canonical(new.model_dump()):
        return None
    prior = {r.id: canonical(r.model_dump()) for r in old.policy.rules}
    later = {r.id: canonical(r.model_dump()) for r in new.policy.rules}
    return {"change": "updated", "changed_rules": _different(prior, later),
            "rule_order_changed": list(prior) != list(later),
            "changed_bindings": _different(old.bindings, new.bindings),
            "subject_type_changed": old.subject_type != new.subject_type}


def _references(result, kind):
    return {r.key: r for r in getattr(result.evidence, kind)} if result else {}


def _edited_records(before, after, old, new):
    """Distinguish edited records from unchanged records reached via a different route."""
    for kind, left, right in (("objects", before.data.facts, after.data.facts),
                              ("relations", before.data.relations, after.data.relations)):
        keys = _references(old, kind).keys() | _references(new, kind).keys()
        for key in sorted(keys):
            a, b = left.get(key), right.get(key)
            if a is b or (a and b and canonical(a.data()) == canonical(b.data())):
                continue
            change = "added" if a is None else "removed" if b is None else "updated"
            yield {"kind": kind, "type": key[0], "id": key[1], "change": change}


def _trace(result):
    if result is None:
        return {}, {}
    # Definition edits and new version pins alone are not changes in observed inputs.
    rules = {r.id: (r.outcome, canonical(r.facts)) for r in result.rule_evaluation.results}
    fields = {k: (f.ambiguous, f.paths) for k, f in result.evidence.bindings.items()}
    return rules, fields


def _delta(old, new, edited, gaps_changed):
    prior_rules, prior_fields = _trace(old)
    later_rules, later_fields = _trace(new)
    rules = _different(prior_rules, later_rules)
    fields = _different(prior_fields, later_fields)
    records = {}
    for kind in ("objects", "relations"):
        prior, later = _references(old, kind), _references(new, kind)
        changes = _different(prior, later)
        if changes:
            records[kind] = [{"type": t, "id": key} for t, key in changes]
    if old is None:
        change = "added"
    elif new is None:
        change = "removed"
    elif old.status != new.status:
        change = "status_changed"
    elif rules or fields or records or gaps_changed or old.reason_code != new.reason_code:
        change = "basis_changed"
    elif edited:
        change = "policy_only"
    else:
        change = "unchanged"
    return {"change": change, "changed_rules": rules, "changed_fields": fields,
            "changed_references": records}


def _side(result, gaps, details):
    if result is None:
        return None
    if details:
        return {**result.model_dump(mode="json"), "gaps": gaps}
    return {"status": result.status, "reason_code": result.reason_code,
            "failed_requirements": result.failed_requirements, "missing_evidence": result.missing_evidence,
            "rule_outcomes": {r.id: r.outcome for r in result.rule_evaluation.results}, "gaps": gaps}


def _counts():
    def statuses():
        return dict(passed=0, failed=0, unknown=0, with_gaps=0)

    return dict(total=0, added=0, removed=0, status_changed=0, basis_changed=0, policy_only=0, unchanged=0,
                before=statuses(), after=statuses(), gaps_added=0, gaps_removed=0)


def _subjects(evaluator):
    lookup = defaultdict(set)
    for key in evaluator.data.facts:
        lookup[key[0]].add(key)
    return {name: lookup[d.subject_type] for name, d in evaluator.data.decisions.items()}


def _evaluate(evaluator, name, batch, subjects, at):
    ids = tuple(key[1] for key in batch if key in subjects)
    if not ids:
        return {}
    result = evaluator.run(Query(name, ids, at))
    return {(result.scope.subject_type, d.subject_id): d for d in result.decisions}


def _pairs(before, after, name, left, right, at):
    keys = sorted(left | right)
    for i in range(0, len(keys), BATCH_SIZE):
        batch = keys[i:i + BATCH_SIZE]
        baseline = _evaluate(before, name, batch, left, at)
        trial = baseline if before is after else _evaluate(after, name, batch, right, at)
        for key in batch:
            yield key, baseline.get(key), trial.get(key)


def compare(before: Evaluator, after: Evaluator, at: datetime, *, show, limit, offset, details):
    """Recheck every (decision, subject type, ID). Keep only one page plus the current batches."""
    prior, later = _subjects(before), _subjects(after)
    summary = _counts()
    decisions = []
    items = []
    matches = 0
    for name in sorted(prior.keys() | later.keys()):
        old = before.data.decisions.get(name)
        new = after.data.decisions.get(name)
        edit = _definition_diff(old, new)
        counts = _counts()
        decisions.append({"name": name, "before_type": old.subject_type if old else None,
                          "after_type": new.subject_type if new else None, "definition": edit, "summary": counts})
        left, right = prior.get(name, set()), later.get(name, set())
        for key, a, b in _pairs(before, after, name, left, right, at):
            gaps_a, gaps_b, added, removed = _gap_diff(a, b)
            delta = _delta(a, b, edit, added or removed)
            change = delta["change"]
            for tally in (summary, counts):
                tally["total"] += 1
                tally[change] += 1
                tally["gaps_added"] += added
                tally["gaps_removed"] += removed
                for side, result, gaps in (("before", a, gaps_a), ("after", b, gaps_b)):
                    if result:
                        tally[side][result.status] += 1
                        tally[side]["with_gaps"] += bool(gaps)
            include = {"all": True, "changed": change != "unchanged", "new-gaps": added > 0,
                       "effects": change not in ("unchanged", "policy_only"),
                       "gaps": bool(gaps_b), "status": change == "status_changed"}
            if not include[show]:
                continue
            if offset <= matches < offset + limit:
                items.append({"decision": name, "subject_type": key[0], "subject_id": key[1], **delta,
                              "edited_records": list(_edited_records(before, after, a, b)),
                              "before": _side(a, gaps_a, details), "after": _side(b, gaps_b, details)})
            matches += 1
    return {"summary": summary, "decisions": decisions, "filter": show, "matched": matches, "items": items,
            "next_offset": offset + limit if offset + limit < matches else None}
